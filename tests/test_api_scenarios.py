"""End-to-end behaviour of every endpoint with providers faked at the network boundary."""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import httpx, pytest, anthropic
import api
from conftest import PW, Resp, login, register
from utils import account_token_manager as tokens

FEATURES = [("/profile/analyze", None), ("/job-fit", {"job_description": "Python dev"}), ("/career-roadmap", None),
            ("/internships/search", None), ("/linkedin/post", {"achievement": "Built X", "post_type": "project"}),
            ("/career-discovery", None)]
post = lambda c, p, b: c.post(p, json=b) if b else c.post(p)

def test_register_duplicates_and_validation(client):
    assert register(client).status_code == 201
    assert register(client, "tester", "new@example.com").status_code == 409
    assert register(client, "tester2", "tester@example.com").status_code == 201  # see test_security_hardening.py
    assert register(client, "x").status_code == 422
    assert register(client, "abc", "nope").status_code == 422

def test_password_hashed_and_sessions_hashed(client, db):
    register(client); r = login(client)
    assert db("select password_hash from users")[0][0].startswith("$argon2id$")
    raw = client.cookies["session_token"]
    assert raw not in str(db("select * from user_sessions"))
    c = r.headers["set-cookie"].lower(); assert "httponly" in c and "samesite=lax" in c

def test_login_failures(client):
    register(client)
    assert login(client, pw="wrong").status_code == 401
    assert login(client, "nobody").status_code == 401
    assert login(client, "' OR 1=1 --").status_code == 401

def test_invalid_expired_and_logged_out_sessions(client, db):
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers={"Cookie": "session_token=bad"}).status_code == 401
    register(client); login(client)
    assert client.get("/me").status_code == 200
    db("update user_sessions set expires_at = now() - interval '1 second'")
    assert client.get("/me").status_code == 401
    login(client); tok = client.cookies["session_token"]
    assert client.post("/logout").status_code == 200
    assert client.get("/me", headers={"Cookie": f"session_token={tok}"}).status_code == 401

def test_emailed_tokens_full_flow(client, ext, db):
    register(client); t = ext.token()
    assert client.post("/verify-email", json={"token": t}).status_code == 401
    login(client)
    assert client.post("/reset-password", json={"token": t, "new_password": PW}).status_code == 400  # wrong purpose
    assert client.post("/verify-email", json={"token": t}).status_code == 200
    assert client.post("/verify-email", json={"token": t}).status_code == 400
    client.post("/forgot-password", json={"email": "tester@example.com"}); t = ext.token()
    db("update account_tokens set expires_at = now() - interval '1 second' where purpose='password_reset'")
    assert client.post("/reset-password", json={"token": t, "new_password": "N" * 15}).status_code == 400
    db("update account_tokens set expires_at = now() + interval '1 hour'")
    assert client.post("/reset-password", json={"token": t, "new_password": "N" * 15}).status_code == 200
    assert client.get("/me").status_code == 401
    assert client.post("/reset-password", json={"token": t, "new_password": PW}).status_code == 400

def test_forgot_password_does_not_enumerate(client, ext):
    register(client); n = len(ext.emails)
    a = client.post("/forgot-password", json={"email": "none@example.com"})
    b = client.post("/forgot-password", json={"email": "tester@example.com"})
    assert (a.status_code, a.json()) == (b.status_code, b.json()) and [e["to"] for e in ext.emails[n:]] == [["tester@example.com"]]

def test_concurrent_reset_single_use(client, db):
    uid = register(client).json()["user_id"]; t = tokens.create_account_token(uid, "password_reset")
    with ThreadPoolExecutor(4) as p:
        codes = list(p.map(lambda i: client.post("/reset-password", json={"token": t, "new_password": f"Password-number-{i}"}).status_code, range(4)))
    assert sorted(codes) == [200, 400, 400, 400]

def test_every_protected_endpoint_auth(client):
    eps = [("GET", "/profile"), ("PUT", "/profile"), ("GET", "/conversations"), ("GET", "/conversations/1"), ("GET", "/events"),
           ("POST", "/events"), ("PATCH", "/events/1"), ("POST", "/events/suggest"), ("POST", "/conversations/1/messages")] + [("POST", f[0]) for f in FEATURES]
    bodies = {"/events": {"title": "x", "event_type": "interview", "event_date": "2030-01-01"}, "/events/1": {"status": "completed"},
              "/events/suggest": {"message": "x"}, "/conversations/1/messages": {"message": "x"}, "/profile": {}, **{k: v for k, v in FEATURES if v}}
    call = lambda m, p: client.request(m, p, json=None if m == "GET" else bodies.get(p)).status_code
    assert {call(*e) for e in eps} == {401}
    register(client); login(client)
    assert {call(*e) for e in eps} == {403}

def test_cross_user(new_user, ext):
    a, b = new_user("alice"), new_user("bobby")
    cid = a.post("/career-discovery").json()["conversation_id"]
    eid = a.post("/events", json={"title": "I", "event_type": "interview", "event_date": "2030-01-01"}).json()["event_id"]
    n = len(ext.claude)
    assert b.get(f"/conversations/{cid}").status_code == 404
    assert b.post(f"/conversations/{cid}/messages", json={"message": "hi"}).status_code == 404
    assert len(ext.claude) == n
    assert b.patch(f"/events/{eid}", json={"status": "cancelled"}).status_code == 404
    assert b.get("/conversations").json() == {"conversations": []} and b.get("/events").json() == {"events": []}
    assert b.get("/profile").json()["profile"]["user_id"] == b.uid

@pytest.mark.parametrize("path,body", FEATURES)
def test_feature_success_and_persistence(new_user, ext, path, body):
    c = new_user(); r = post(c, path, body)
    assert r.status_code == 200, r.text
    d = c.get(f"/conversations/{r.json()['conversation_id']}").json()
    assert [m["role"] for m in d["messages"]] == ["user", "assistant"] and d["messages"][1]["content"] == "AI answer"
    assert ext.claude[-1]["system"] and len(ext.claude) == 1

def _errs():
    rq = httpx.Request("POST", "https://x")
    return [(anthropic.APITimeoutError(rq), 504), (anthropic.APIConnectionError(request=rq), 502),
            (anthropic.RateLimitError("x", response=httpx.Response(429, request=rq), body=None), 502)]

@pytest.mark.parametrize("path,body", FEATURES)
def test_claude_failures_leave_no_conversation(new_user, ext, path, body):
    c = new_user()
    for err, code in _errs():
        api.limiter.reset(); ext.claude_error = err; assert post(c, path, body).status_code == code
    ext.claude_error = None
    for text, stop in (("", "end_turn"), ("  ", "end_turn"), ("x", "refusal")):
        api.limiter.reset(); ext.text, ext.stop = text, stop; assert post(c, path, body).status_code == 502
    assert c.get("/conversations").json()["conversations"] == []

def test_apify_and_jsearch_failures(new_user, ext):
    c = new_user()
    for hook in (lambda m, u: Resp({}, 500), lambda m, u: Resp(ValueError("bad json")), lambda m, u: Resp({"data": {"id": "r", "status": "FAILED"}}), lambda m, u: Resp([])):
        api.limiter.reset(); ext.apify_hook = hook; assert c.post("/profile/analyze?refresh=true").status_code == 502
    for r in (Resp({}, 500), Resp({"status": "ERROR"}), Resp({"data": {"jobs": ["x"]}}), Resp([])):
        api.limiter.reset(); ext.jsearch_resp = r; assert c.post("/internships/search").status_code == 502
    assert not ext.claude

def test_features_need_profile(new_user, ext):
    c = new_user(profile=False, scraped=False)
    for p, b in FEATURES[:-1]: assert post(c, p, b).status_code == 400
    assert not ext.claude and not ext.apify
    assert c.post("/career-discovery").status_code == 200

def test_listings_reach_claude(new_user, ext):
    c = new_user(); c.post("/internships/search")
    assert "https://realco.example/apply/1" in ext.claude[0]["messages"][0]["content"]

def test_followup_context(new_user, ext):
    c = new_user(); cid = c.post("/job-fit", json={"job_description": "UNIQUE-JD"}).json()["conversation_id"]
    c.post("/events", json={"title": "UNIQUE-EVENT", "event_type": "interview", "event_date": "2030-01-01"})
    assert c.post(f"/conversations/{cid}/messages", json={"message": "why?"}).status_code == 200
    m = ext.claude[-1]["messages"]
    assert [x["role"] for x in m] == ["user", "assistant", "user"]
    assert "UNIQUE-JD" in m[-1]["content"] and "UNIQUE-EVENT" in m[-1]["content"] and "_updated_at" not in m[-1]["content"]

def test_concurrent_followups_no_corruption(new_user, ext):
    c = new_user(); cid = c.post("/career-discovery").json()["conversation_id"]
    barrier = threading.Barrier(2, timeout=10); ext.claude_hook = lambda kw: barrier.wait()
    with ThreadPoolExecutor(2) as p:
        codes = list(p.map(lambda i: c.post(f"/conversations/{cid}/messages", json={"message": f"m{i}"}).status_code, range(2)))
    assert sorted(codes) == [200, 409]
    assert [m["role"] for m in c.get(f"/conversations/{cid}").json()["messages"]] == ["user", "assistant"] * 2

def test_db_rollback_new_conversation(new_user, ext, db):
    c = new_user(); db("alter table messages add constraint boom check (role <> 'assistant')")
    assert c.post("/career-discovery").status_code == 503
    assert db("select count(*) from conversations")[0][0] == 0 and db("select count(*) from messages")[0][0] == 0

@pytest.mark.parametrize("stage,code", [("apify_hook", 409), ("claude_hook", 200)])
def test_url_change_during_analysis(new_user, ext, stage, code):
    c = new_user(scraped=False)
    def change(*args): c.put("/profile", json={"linkedin_url": "https://linkedin.com/in/other"})
    setattr(ext, stage, change)
    assert c.post("/profile/analyze").status_code == code
    assert c.get("/profile").json()["profile"]["profile_data"] is None  # never stale data for the new URL

def test_event_rules(new_user):
    c = new_user(); base = {"title": "I", "event_type": "interview", "event_date": (date.today() + timedelta(9)).isoformat()}
    ids = [c.post("/events", json=base).json()["event_id"] for _ in range(2)]; assert ids[0] == ids[1]
    for bad in ({"event_date": "2026-02-30"}, {"event_date": "x"}, {"event_type": "party"}, {"title": " "}, {"extra": 1}):
        assert c.post("/events", json={**base, **bad}).status_code == 422
    assert c.post("/events", json={**base, "event_date": "2020-01-01"}).status_code == 400
    with ThreadPoolExecutor(5) as p:
        assert len(set(p.map(lambda i: c.post("/events", json={**base, "title": "race"}).json()["event_id"], range(5)))) == 1
    assert c.patch(f"/events/{ids[0]}", json={"status": "bogus"}).status_code == 422
    assert c.patch(f"/events/{ids[0]}", json={"status": "completed"}).status_code == 200
    assert ids[0] not in [e["event_id"] for e in c.get("/events").json()["events"]]

def test_suggest_does_not_save(new_user, ext):
    c = new_user(); ext.text = '{"title":"I","event_type":"interview","event_date":"2030-01-01"}'
    assert c.post("/events/suggest", json={"message": "x"}).json()["event"]["title"] == "I"
    assert c.get("/events").json()["events"] == []
    ext.text = "null"; assert c.post("/events/suggest", json={"message": "x"}).json() == {"event": None, "events": []}

def test_timezone_boundary(new_user, monkeypatch):
    import utils.event_manager as em, datetime as dt
    class Fixed(dt.datetime):
        @classmethod
        def now(cls, tz=None): return cls(2030, 1, 2, 3, 0, tzinfo=dt.timezone.utc).astimezone(tz)
    c = new_user(); c.post("/events", json={"title": "I", "event_type": "interview", "event_date": "2030-01-01"})
    monkeypatch.setattr(em, "datetime", Fixed)
    assert len(em.get_upcoming_events(c.uid, "America/New_York")) == 1 and em.get_upcoming_events(c.uid, "UTC") == []

def test_rate_limits_feature_and_daily(new_user, ext):
    c = new_user()
    assert [c.post("/career-roadmap").status_code for _ in range(6)] == [200] * 5 + [429]
    api.limiter.reset(); d = new_user("other")
    assert d.post("/career-roadmap").status_code == 200

def test_cors(client):
    h = {"Origin": "http://localhost:5173", "Access-Control-Request-Method": "PUT", "Access-Control-Request-Headers": "content-type"}
    r = client.options("/profile", headers=h); assert r.headers["access-control-allow-credentials"] == "true"
    assert "access-control-allow-origin" not in client.options("/profile", headers={**h, "Origin": "https://evil.test"}).headers
    for o in ("https://evil.test", "null", "http://localhost:5173.evil.test"):
        assert client.post("/logout", headers={"Origin": o}).status_code == 403
    assert client.get("/me", headers={"Origin": "http://localhost:5173"}).headers["access-control-allow-origin"] == "http://localhost:5173"

def test_missing_env(new_user, ext, monkeypatch):
    c = new_user()
    monkeypatch.delenv("ANTHROPIC_API_KEY"); assert c.post("/career-roadmap").status_code == 503
    monkeypatch.delenv("JSEARCH_API_KEY"); assert c.post("/internships/search").status_code == 503
    monkeypatch.delenv("APIFY_API_KEY"); assert c.post("/profile/analyze").status_code == 503
    monkeypatch.delenv("DATABASE_URL"); monkeypatch.delenv("DB_HOST", raising=False); assert c.get("/me").status_code == 503

def test_db_down(client, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@127.0.0.1:1/x"); r = login(client)
    assert r.status_code == 503 and "127.0.0.1" not in r.text
