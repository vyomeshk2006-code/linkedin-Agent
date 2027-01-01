"""Regression tests for the December 2026 backend audit findings."""
import threading
import pytest
import api
from conftest import PW, URL, Resp, login, register
from utils.ai_slots import AISlots
from utils.profile_manager import get_user_profile

def msg(c, cid, m): return c.post(f"/conversations/{cid}/messages", json={"message": m})

def test_single_ip_cannot_lock_victim(client, monkeypatch):
    register(client)
    assert [login(client, pw="wrong").status_code for _ in range(25)] == [401] * 5 + [429] * 20
    for _ in range(15): api.limiter.limiter.hit(api.FAILED_PER_ADDRESS, "login-address", "tester", "testclient")
    address = {"value": "testclient"}
    monkeypatch.setattr(api, "get_remote_address", lambda request: address["value"])
    for limit in api.limiter._route_limits["api.login"]: monkeypatch.setattr(limit, "key_func", lambda request: "minute" + address["value"])
    blocked = login(client); assert blocked.status_code == 429 and "retry-after" in blocked.headers
    address["value"] = "9.9.9.9"; assert login(client, "TESTER").status_code == 200

def test_account_wide_guessing_is_limited(client):
    register(client)
    for i in range(200): api.limiter.limiter.hit(api.FAILED_PER_ACCOUNT, "login-account", "tester")
    assert login(client).status_code == 429

def test_rejected_requests_do_not_burn_daily_quota(new_user, ext):
    c = new_user(); [c.post("/profile/analyze") for _ in range(50)]
    print("claude calls", len(ext.claude)); r = c.post("/job-fit", json={"job_description": "x"}); assert r.status_code == 200, r.text

def test_real_owner_recovers_squatted_email(client, ext):
    register(client, "attacker", "victim@example.com")
    assert client.post("/verify-email", json={"token": ext.token(0)}).status_code == 401  # victim is not signed in
    login(client, "attacker"); assert client.get("/me").json()["email_verified"] is False
    client.post("/forgot-password", json={"email": "victim@example.com"})
    assert client.post("/reset-password", json={"token": ext.token(), "new_password": "Owner-password-1234"}).status_code == 200
    assert client.get("/me").status_code == 401 and login(client, "attacker").status_code == 401
    assert login(client, "attacker", "Owner-password-1234").status_code == 200 and client.get("/me").json()["email_verified"] is True

def test_verification_link_needs_matching_account(client, ext):
    register(client, "usera"); register(client, "userb"); login(client, "userb")
    assert client.post("/verify-email", json={"token": ext.token(0)}).status_code == 400
    login(client, "usera"); assert client.post("/verify-email", json={"token": ext.token(0)}).status_code == 200

def test_unverified_owner_can_recover_password(client, ext):
    register(client); n = len(ext.emails); client.post("/forgot-password", json={"email": "tester@example.com"}); assert len(ext.emails) == n + 1

def test_post_uses_real_actor_name_field(new_user, ext):
    c = new_user(scraped=False); ext.profile = {"full_name": "Ada Lovelace", "headline": "CS", "experiences": [{"title": "TA"}], "skills": ["Rust"]}
    c.post("/profile/analyze"); c.post("/linkedin/post", json={"achievement": "x", "post_type": "project"}); t = ext.claude[-1]["messages"][0]["content"]; print(t[:220]); assert "Ada Lovelace" in t

def test_case_insensitive_username(client):
    register(client, "tester", "a@example.com"); assert register(client, "Tester", "b@example.com").status_code == 409

def test_case_insensitive_verified_email(client, ext):
    register(client, "usera", "a@example.com"); register(client, "userb", "A@example.com")
    login(client, "usera"); assert client.post("/verify-email", json={"token": ext.token(0)}).status_code == 200
    login(client, "userb"); assert client.post("/verify-email", json={"token": ext.token(1)}).status_code == 400

def test_forgot_password_email_case(client, ext, db):
    register(client, "tester", "Jane@example.com"); db("update users set email_verified=true"); n = len(ext.emails)
    client.post("/forgot-password", json={"email": "jane@example.com"}); assert len(ext.emails) == n + 1

def test_missing_user_still_verifies_a_hash(client, monkeypatch):
    from utils import auth
    real, calls = auth.verify_password, []
    monkeypatch.setattr(auth, "verify_password", lambda p, h: (calls.append(h), real(p, h))[1])
    assert auth.authenticate_session("missing", "wrong") is None and calls == [auth.DUMMY_HASH]

def test_reset_during_login_leaves_no_session(client, db, monkeypatch):
    from utils import auth
    register(client); real = auth.verify_password
    def verify(p, h): db("update users set password_hash = 'changed'"); return real(p, h)
    monkeypatch.setattr(auth, "verify_password", verify)
    assert login(client).status_code == 401 and db("select count(*) from user_sessions")[0][0] == 0

@pytest.mark.parametrize("path,body", [("/register", {"full_name": "a\x00", "username": "abc", "email": "a@example.com", "password": PW}), ("/login", {"username": "ab\x00c", "password": "x"})])
def test_nul_input_is_422(client, path, body):
    r = client.post(path, json=body); print(r.status_code, r.text); assert r.status_code == 422

def test_nul_does_not_waste_claude_call(new_user, ext):
    c = new_user(); r = c.post("/job-fit", json={"job_description": "Python\x00 dev"}); print(r.status_code, "claude calls", len(ext.claude)); assert not ext.claude

def test_nul_in_scraped_profile(new_user, ext):
    c = new_user(scraped=False); ext.profile = {"fullName": "x", "about": "bad\x00char"}; r = c.post("/profile/analyze"); print(r.status_code, r.text); assert r.status_code == 200

def test_surrogate_body(client):
    r = client.post("/login", content=b'{"username":"\\ud800abc","password":"x"}', headers={"Content-Type": "application/json"}); print(r.status_code); assert r.status_code == 422

def test_password_not_echoed(client):
    r = register(client, pw="MySecret123"); print(r.text); assert "MySecret123" not in r.text

@pytest.mark.parametrize("tz", ["America", "Europe", ""])
def test_timezone_directory(new_user, tz):
    c = new_user(); r = c.put("/profile", json={"linkedin_url": URL, "timezone": tz}); print(r.status_code); assert r.status_code == 422

def test_partial_profile_put_keeps_data(new_user):
    c = new_user(); assert c.put("/profile", json={"timezone": "America/New_York"}).status_code in (200, 422)
    p = get_user_profile(c.uid); print(p); assert p["profile_data"] and p["linkedin_url"]

def test_scrape_survives_claude_failure(new_user, ext):
    c = new_user(scraped=False); ext.stop = "refusal"
    assert c.post("/profile/analyze").status_code == 502
    assert get_user_profile(c.uid)["profile_data"]

def test_reanalysis_reuses_fresh_profile(new_user, ext, db):
    runs = lambda: sum(m == "POST" for m, *_ in ext.apify)
    c = new_user(scraped=False); c.post("/profile/analyze"); c.post("/profile/analyze"); assert runs() == 2
    assert c.post("/profile/analyze?refresh=true").status_code == 200 and runs() == 4
    api.limiter.reset(); db("update user_profiles set scraped_at = now() - interval '25 hours'"); c.post("/profile/analyze"); assert runs() == 6

def test_posts_failure_does_not_lose_profile(new_user, ext):
    c = new_user(scraped=False); ext.apify_hook = lambda m, u: Resp({}, 500) if "posts" in u else None
    r = c.post("/profile/analyze"); print(r.status_code); assert r.status_code == 200

def test_missing_claude_key_checked_before_paid_scrape(new_user, ext, monkeypatch):
    c = new_user(); monkeypatch.delenv("ANTHROPIC_API_KEY"); print(c.post("/profile/analyze").status_code); print(len(ext.apify)); assert not ext.apify

@pytest.mark.parametrize("failures,code,aborted", [(1, 200, False), (99, 502, True)])
def test_poll_errors(new_user, ext, failures, code, aborted):
    seen = []
    def hook(m, u):
        seen.append(u)
        if m == "POST" and "enrichment" in u: return Resp({"data": {"id": "r1", "status": "RUNNING"}})
        if u.endswith("/actor-runs/r1"):
            if seen.count(u) <= failures: return Resp({}, 503)
            return Resp({"data": {"status": "SUCCEEDED", "defaultDatasetId": "ds-profile"}})
    ext.apify_hook = hook; c = new_user(scraped=False)
    assert c.post("/profile/analyze").status_code == code and any("abort" in u for u in seen) is aborted

def test_truncated_answer(new_user, ext):
    c = new_user(); ext.text, ext.stop = "long useful roadmap " * 500, "max_tokens"; r = c.post("/career-roadmap"); print(r.status_code, r.text, ext.claude[0]["max_tokens"]); assert r.status_code == 200 and "length limit" in r.json()["response"]

def test_long_conversation_keeps_original_answer(new_user, ext):
    c = new_user(); ext.text = "ORIGINAL-ANALYSIS"; cid = c.post("/career-roadmap").json()["conversation_id"]; ext.text = "ok"
    for i in range(6): msg(c, cid, f"q{i}")
    assert "ORIGINAL-ANALYSIS" in str(ext.claude[-1])

def test_event_context_and_count_bounded(new_user, ext):
    from utils import event_manager as em
    from utils.errors import ConflictError
    c = new_user()
    for i in range(em.MAX_UPCOMING_EVENTS): em.create_career_event(c.uid, f"e{i}", "career_event", "2090-01-01", "x" * 4000)
    with pytest.raises(ConflictError): em.create_career_event(c.uid, "extra", "career_event", "2090-01-01")
    assert c.post("/events", json={"title": "extra", "event_type": "interview", "event_date": "2090-01-01"}).status_code == 409
    c.post("/career-discovery"); assert len(ext.claude[-1]["messages"][0]["content"]) < 15_000

def test_unlisted_links_are_flagged(new_user, ext):
    c = new_user(); ext.text = "Apply: https://realco.example/apply/1. Also [FakeCorp](https://fakecorp.example/apply)."
    r = c.post("/internships/search").json()
    assert r["unlisted_links"] == ["https://fakecorp.example/apply"] and r["job_listings"][0]["apply_link"] == "https://realco.example/apply/1"

def test_lookalike_link_is_flagged(new_user, ext):
    c = new_user(); ext.text = "https://realco.example/apply/12345 https://realco.example/apply/1.evil.test https://realco.example/apply/1"
    assert len(c.post("/internships/search").json()["unlisted_links"]) == 2

def test_script_apply_link_dropped(new_user, ext):
    c = new_user(); ext.jobs[0]["job_apply_link"] = "javascript:alert(1)"
    assert c.post("/internships/search").json()["job_listings"][0]["apply_link"] is None

@pytest.mark.parametrize("market,sent", [("India", "in"), ("Tampa, FL", "us"), ("London, United Kingdom", "gb"), ("Europe", None), ("Georgia", None), ("Bangalore, IN", None)])
def test_internship_country_follows_market(new_user, ext, market, sent):
    c = new_user(); c.put("/profile", json={"target_market": market}); r = c.post("/internships/search")
    if sent: assert r.status_code == 200 and ext.jsearch[0]["country"] == sent
    else:
        assert (r.status_code, r.json()["code"]) == (400, "COUNTRY_REQUIRED") and not ext.jsearch
        assert c.post("/internships/search?country=DE").status_code == 200 and ext.jsearch[0]["country"] == "de"

def test_analysis_requires_target_role(new_user, ext):
    c = new_user(profile=False, scraped=False); c.put("/profile", json={"linkedin_url": URL}); r = c.post("/profile/analyze"); print(r.status_code); assert "Target Role: None" not in str(ext.claude)

def test_actionable_error(new_user):
    r = new_user(scraped=False).post("/job-fit", json={"job_description": "x"}); print(r.text); assert "analyze" in r.text.lower()

def test_fenced_event_json(new_user, ext):
    c = new_user(); ext.text = '```json\n{"title":"I","event_type":"interview","event_date":"2030-01-01"}\n```'; r = c.post("/events/suggest", json={"message": "x"}); print(r.status_code); assert r.status_code == 200

def test_two_events(new_user, ext):
    c = new_user(); ext.text = '[{"title":"I","event_type":"interview","event_date":"2030-01-01"},{"title":"A","event_type":"assessment","event_date":"2030-01-02"}]'; r = c.post("/events/suggest", json={"message": "x"}); assert r.status_code == 200 and len(r.json()["events"]) == 2

def test_near_duplicate_events(new_user):
    c = new_user(); b = {"title": "Interview", "event_type": "interview", "event_date": "2030-01-01"}
    ids = {c.post("/events", json=x).json()["event_id"] for x in (b, {**b, "title": "interview"}, {**b, "description": "With Bob"})}; assert len(ids) == 1
    # A different description can be a second interview on the same day.
    assert c.post("/events", json={**b, "description": "With Ann"}).json()["event_id"] not in ids

def test_reactivation_duplicate(new_user):
    c = new_user(); b = {"title": "I", "event_type": "interview", "event_date": "2030-01-01"}
    a = c.post("/events", json=b).json()["event_id"]; c.patch(f"/events/{a}", json={"status": "cancelled"}); c.post("/events", json=b); c.patch(f"/events/{a}", json={"status": "upcoming"})
    assert len(c.get("/events").json()["events"]) == 1

def test_past_event_still_listable(new_user, db):
    c = new_user(); c.post("/events", json={"title": "I", "event_type": "interview", "event_date": "2030-01-01"}); db("update career_events set event_date = current_date - 3"); assert c.get("/events").json()["events"] == []
    assert len(c.get("/events?include_past=true").json()["events"]) == 1

def test_failed_emails_do_not_consume_throttle(client, ext):
    ext.mail_status = 500; register(client); login(client)
    for _ in range(2): client.post("/resend-verification")
    api.limiter.reset(); ext.mail_status = 200; n = len(ext.emails); client.post("/resend-verification"); assert len(ext.emails) == n + 1

def test_expired_rows_cleaned(client, db):
    register(client); login(client); db("update user_sessions set expires_at = now() - interval '1 day'"); login(client); assert db("select count(*) from user_sessions")[0][0] == 1

def test_connections_are_reused(new_user, ext):
    from utils import database
    c = new_user(); cid = c.post("/career-discovery").json()["conversation_id"]; msg(c, cid, "x")
    assert database._pool.get_stats()["connections_num"] <= 2

def test_slow_provider_does_not_block_api(new_user, ext, client, monkeypatch):
    import anyio; from concurrent.futures import ThreadPoolExecutor
    gate = threading.Event(); entered = threading.Semaphore(0)
    users = [new_user(f"user{i}") for i in range(4)]
    limiter = client.portal.call(anyio.to_thread.current_default_thread_limiter); old = limiter.total_tokens
    for u in users: u.portal = client.portal; u._transport.portal_factory = client._transport.portal_factory
    client.portal.call(setattr, limiter, "total_tokens", 4)  # defaults are 40 threads and 20 slots
    monkeypatch.setattr(api, "AI_SLOTS", AISlots(3, per_user=2))
    ext.claude_hook = lambda kw: (entered.release(), gate.wait(10))
    try:
        with ThreadPoolExecutor(5) as p:
            busy = [p.submit(u.post, "/career-discovery") for u in users[:3]]
            assert all(entered.acquire(timeout=5) for _ in busy)
            try:
                assert p.submit(client.get, "/").result(timeout=3).status_code == 200
                r = p.submit(users[3].post, "/career-discovery").result(timeout=3)
                assert r.status_code == 503 and "retry-after" in r.headers
            finally: gate.set()
            assert [f.result().status_code for f in busy] == [200] * 3
        assert users[3].post("/career-discovery").status_code == 200  # slots are released
    finally: client.portal.call(setattr, limiter, "total_tokens", old)

@pytest.mark.parametrize("u,slug", [("linkedin.com/in/jane", "jane"), ("http://www.linkedin.com/in/jane", "jane"), ("https://www.linkedin.com/in/jane/en", "jane"),
    ("https://www.linkedin.com/in/jos\u00e9", "jos%C3%A9"), ("https://www.linkedin.com/in/jos%c3%a9/", "jos%C3%A9")])
def test_common_linkedin_urls(u, slug): assert api.ProfileRequest(linkedin_url=u).linkedin_url == f"https://www.linkedin.com/in/{slug}/"

@pytest.mark.parametrize("u", ["https://www.linkedin.com/in/%2e%2e", "https://www.linkedin.com/in/a%2fb", "ftp://linkedin.com/in/a", "https://a@linkedin.com/in/a", "https://linkedin.com.evil.test/in/a", "javascript:alert(1)"])
def test_unsafe_urls(u):
    with pytest.raises(ValueError): api.ProfileRequest(linkedin_url=u)

def test_profile_put_rules(new_user):
    c = new_user(); assert c.put("/profile", json={"target_role": None}).status_code == 200
    p = get_user_profile(c.uid); assert p["target_role"] is None and p["profile_data"]
    c.put("/profile", json={"linkedin_url": None}); assert get_user_profile(c.uid)["profile_data"] is None
    assert c.put("/profile", json={"timezone": None}).status_code == 422

def test_migration_applies_to_old_database(db):
    from conftest import REPO; import psycopg
    for name in ("username_lower", "email", "verified_email"): db(f"drop index idx_users_{name}")
    db("alter table users add constraint users_email_key unique (email)")  # the original schema
    with psycopg.connect(db.dsn, autocommit=True) as c:
        for path in sorted((REPO / "database/migrations").glob("*.sql")): c.execute(path.read_text())
    db("insert into users (full_name, username, email, password_hash) values ('a','Bob','a@x','h')")
    with pytest.raises(psycopg.errors.UniqueViolation): db("insert into users (full_name, username, email, password_hash) values ('a','bob','b@x','h')")
    db("insert into users (full_name, username, email, password_hash) values ('a','amy','A@x','h')")
    db("update users set email_verified = true where username = 'Bob'")
    with pytest.raises(psycopg.errors.UniqueViolation): db("update users set email_verified = true where username = 'amy'")

def test_dotdot_url():
    with pytest.raises(ValueError): api.ProfileRequest(linkedin_url="https://www.linkedin.com/in/..")

def test_big_id(new_user):
    r = new_user().get("/conversations/99999999999999999999999"); print(r.status_code); assert r.status_code in (404, 422)

def test_rate_limit_error_shape(client):
    r = [login(client, "nobody") for _ in range(6)][-1]; print(r.status_code, r.text, dict(r.headers)); assert "detail" in r.json() and "retry-after" in r.headers
