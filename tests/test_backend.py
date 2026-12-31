import os
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import pytest
from fastapi.testclient import TestClient

import api
from agent import conversation_service as service
from agent.event_extractor import extract_career_events
from agent.internship_advisor import find_internships
from utils import auth, account_token_manager as tokens, profile_manager as profiles
from utils.conversation_manager import get_conversation, append_exchange, get_user_conversations
from utils.message_manager import get_conversation_history
from utils.errors import UpstreamError, ConflictError
from utils.session_manager import get_session_user

PASSWORD = "Local-only-testing-password!"
NEW_PASSWORD = "Another-local-only-password!"


@pytest.fixture(autouse=True)
def reset_limits():
    api.limiter.reset()


@pytest.fixture
def database(monkeypatch):
    dsn = os.getenv("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TEST_DATABASE_URL for real PostgreSQL testing")
    name = "test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        try:
            test_dsn = make_conninfo(dsn, options=f"-csearch_path={name}")
            with psycopg.connect(test_dsn, autocommit=True) as conn:
                conn.execute((Path(__file__).parents[1] / "database/schema.sql").read_text())
            monkeypatch.setenv("DATABASE_URL", test_dsn)
            monkeypatch.delenv("DB_SSLMODE", raising=False)
            yield test_dsn
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


@pytest.fixture
def user(database):
    uid = auth.register_user("Test", "tester", "tester@example.com", PASSWORD)
    assert auth.verify_email(tokens.create_account_token(uid, "email_verification"))
    return uid


def test_validation():
    with pytest.raises(ValueError):
        api.ProfileRequest(linkedin_url="https://evil.test/in/linkedin.com")
    with pytest.raises(ValueError):
        api.ProfileRequest(timezone="Invalid/Zone")
    with pytest.raises(ValueError):
        api.JobFitRequest(job_description=" ")
    assert api.ProfileRequest(linkedin_url="https://linkedin.com/in/sample?x=1").linkedin_url == "https://www.linkedin.com/in/sample/"


def test_cors():
    with TestClient(api.app) as client:
        result = client.options("/login", headers={"Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "Content-Type"})
        assert result.status_code == 200
        assert result.headers["access-control-allow-origin"] == "http://localhost:5173"
        assert client.post("/logout", headers={"Origin": "https://untrusted.test"}).status_code == 403


def test_limit_login():
    with patch.object(api, "authenticate_session", return_value=None) as login, TestClient(api.app) as client:
        for _ in range(5):
            assert client.post("/login", json={"username": "tester", "password": "incorrect"}).status_code == 401
        assert client.post("/login", json={"username": "tester", "password": "incorrect"}).status_code == 429
        assert login.call_count == 5


def test_live_listings_prompt():
    with patch("agent.internship_advisor.ask_claude", return_value="result") as call:
        result = find_internships({"skills": ["Python"]}, "SWE", "US", context={"task_input": {
            "job_listings": [{"company": "Example Co", "apply_link": "https://example.com/jobs/123"}],
            "retrieved_at": "2026-01-01"}})
        assert result == "result"
        assert "https://example.com/jobs/123" in call.call_args.args[0]


@pytest.mark.parametrize("answer", ["garbage", '{"title":"test","event_type":"bad","event_date":"2030-01-01"}'])
def test_bad_event_output(answer):
    with patch("agent.event_extractor.ask_claude", return_value=answer):
        with pytest.raises(UpstreamError):
            extract_career_events("interview", "2026-01-01", "UTC")


def test_expired_event_output():
    with patch("agent.event_extractor.ask_claude", return_value='{"title":"Interview","event_type":"interview","event_date":"2025-01-01"}'):
        assert extract_career_events("interview", "2026-01-01", "UTC") == []


def test_account_lifecycle(database):
    with patch("utils.account_service.send_email") as send, TestClient(api.app) as client:
        with patch.dict(os.environ, {"FRONTEND_URL": "http://localhost:5173"}):
            result = client.post("/register", json={"full_name":"Tester","username":"tester","email":"tester@example.com","password":PASSWORD})
            assert result.status_code == 201
            uid = result.json()["user_id"]
            assert send.call_count == 1
            assert client.post("/login", json={"username":"tester","password":PASSWORD}).status_code == 200
            assert client.get("/me").json()["email_verified"] is False
            assert client.get("/profile").status_code == 403
            assert client.post("/verify-email", json={"token":"bad"}).status_code == 400
            verification = tokens.create_account_token(uid, "email_verification")
            assert client.post("/verify-email", json={"token":verification}).status_code == 200
            assert client.post("/verify-email", json={"token":verification}).status_code == 400
            assert client.get("/me").json()["email_verified"] is True
            old_session = client.cookies["session_token"]
            assert get_session_user(old_session) == uid
            assert client.post("/forgot-password", json={"email":"tester@example.com"}).status_code == 200
            assert send.call_count == 2
            reset = tokens.create_account_token(uid, "password_reset")
            other = tokens.create_account_token(uid, "password_reset")
            assert client.post("/reset-password", json={"token": reset, "new_password":NEW_PASSWORD}).status_code == 200
            assert get_session_user(old_session) is None
            assert client.get("/me").status_code == 401
            assert client.post("/reset-password", json={"token":reset,"new_password":PASSWORD}).status_code == 400
            assert client.post("/reset-password", json={"token":other,"new_password":PASSWORD}).status_code == 400
            assert client.post("/login", json={"username":"tester","password":PASSWORD}).status_code == 401
            assert client.post("/login", json={"username":"tester","password":NEW_PASSWORD}).status_code == 200
            assert client.post("/logout").status_code == 200
            assert client.get("/me").status_code == 401


def test_profile_cache(user):
    first = "https://www.linkedin.com/in/first/"
    profiles.save_user_profile(user, first, "SWE", "US")
    assert profiles.save_scraped_profile(user, {"skills": ["Python"]}, first)
    profiles.save_user_profile(user, first, "ML", "US")
    assert profiles.get_user_profile(user)["profile_data"] is not None
    profiles.save_user_profile(user, "https://linkedin.com/in/second", "ML", "US")
    assert profiles.get_user_profile(user)["profile_data"] is None
    assert not profiles.save_scraped_profile(user, {"skills": ["Python"]}, first)


def test_conversation_atomicity_and_ownership(user):
    with patch.object(service, "ask_claude", side_effect=UpstreamError("Claude")):
        with pytest.raises(UpstreamError):
            service.begin_career_discovery(user)
    assert not get_user_conversations(user)
    with patch.object(service, "ask_claude", return_value="Question?"):
        cid, _ = service.begin_career_discovery(user)
    assert len(get_conversation_history(user, cid)) == 2
    other = auth.register_user("Other", "other", "other@example.com", PASSWORD)
    assert get_conversation(other, cid) is None
    assert service.handle_followup(other, cid, "hello") is None
    version = get_conversation(user, cid)["updated_at"]
    with patch.object(service, "ask_claude", side_effect=UpstreamError("Claude")):
        with pytest.raises(UpstreamError):
            service.handle_followup(user, cid, "hello")
    assert len(get_conversation_history(user, cid)) == 2
    with patch.object(service, "ask_claude", return_value="Answer"):
        assert service.handle_followup(user, cid, "hello") == "Answer"
    assert len(get_conversation_history(user, cid)) == 4
    with pytest.raises(ConflictError):
        append_exchange(user, cid, version, "stale", "stale")
    assert len(get_conversation_history(user, cid)) == 4


def test_events(user):
    event = {"title":"Interview","event_type":"interview","event_date": (date.today()+timedelta(days=3)).isoformat()}
    first = service.confirm_career_event(user, event)
    assert service.confirm_career_event(user, event) == first
    with pytest.raises(ValueError):
        service.confirm_career_event(user, dict(event, event_date="2000-01-01"))


def test_token_throttle(user):
    for _ in range(3):
        assert tokens.create_account_token(user, "password_reset", throttle=True)
    assert tokens.create_account_token(user, "password_reset", throttle=True) is None


def test_reset_rollback(user, database):
    token = tokens.create_account_token(user, "password_reset")
    with psycopg.connect(database) as conn:
        conn.execute("ALTER TABLE user_sessions RENAME TO temporarily_unavailable")
    with pytest.raises(psycopg.errors.UndefinedTable):
        auth.reset_password(token, NEW_PASSWORD)
    with psycopg.connect(database) as conn:
        conn.execute("ALTER TABLE temporarily_unavailable RENAME TO user_sessions")
    assert auth.authenticate_session("tester", PASSWORD)[0] == user
    assert auth.reset_password(token, NEW_PASSWORD)
