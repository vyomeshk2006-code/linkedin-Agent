"""Per-user AI limits, private registration, production settings and lockout recovery."""
import os, subprocess, sys, threading
from concurrent.futures import ThreadPoolExecutor
import pytest
import api
from conftest import REPO, login, register
from utils import account_token_manager as tokens
from utils.ai_slots import AISlots
from utils.errors import ConfigurationError
from utils.settings import load_security_settings

NEW_PW = "Another-local-only-password!"

# ---------------------------------------------------------------- 1. AI slots

@pytest.fixture
def slots(monkeypatch):
    value = AISlots(20, per_user=2); monkeypatch.setattr(api, "AI_SLOTS", value); return value

def test_application_allows_two_per_user():
    assert (api.AI_SLOTS.per_user, api.AI_SLOTS.total) == (2, 20)

def test_third_simultaneous_request_rejected(new_user, ext, slots):
    a, b = new_user("alice"), new_user("bobby")
    gate, entered = threading.Event(), threading.Semaphore(0)
    ext.claude_hook = lambda kw: (entered.release(), gate.wait(15))
    with ThreadPoolExecutor(3) as pool:
        try:
            busy = [pool.submit(a.post, "/career-discovery"), pool.submit(a.post, "/career-roadmap")]
            assert all(entered.acquire(timeout=10) for _ in busy)
            r = a.post("/job-fit", json={"job_description": "x"})
            assert r.status_code == 429 and "two AI requests" in r.json()["detail"] and r.headers["retry-after"]
            other = pool.submit(b.post, "/career-discovery"); assert entered.acquire(timeout=10)
            assert a.get("/profile").status_code == 200
        finally: gate.set()
        assert [f.result().status_code for f in [*busy, other]] == [200] * 3
    ext.claude_hook = None
    assert slots.active() == 0 and a.post("/job-fit", json={"job_description": "x"}).status_code == 200

def test_slots_released_after_every_failure(new_user, ext, slots, monkeypatch):
    c = new_user(); body = {"json": {"job_description": "x"}}
    def outcome(code, path="/job-fit", **kw):
        assert c.post(path, **(kw or body)).status_code == code and slots.active() == 0
    ext.claude_error = RuntimeError("unexpected"); outcome(500)
    ext.claude_error = None; ext.stop = "refusal"; outcome(502); ext.stop = "end_turn"
    outcome(422, json={}); outcome(404, "/conversations/999/messages", json={"message": "x"})
    monkeypatch.delenv("ANTHROPIC_API_KEY"); outcome(503); monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    for _ in range(12): c.post("/job-fit", **body)
    outcome(429)  # hourly limit, after the slot was taken

def test_blocked_request_does_not_use_quota(new_user, ext, slots):
    c = new_user(); slots.acquire(c.uid); slots.acquire(c.uid)
    assert {c.post("/career-roadmap").status_code for _ in range(60)} == {429}
    slots.release(c.uid); assert c.post("/career-roadmap").status_code == 200

def test_slot_accounting():
    s = AISlots(3, per_user=2)
    assert [s.acquire(1), s.acquire(1), s.acquire(1), s.acquire(2), s.acquire(2)] == [None, None, "user", None, "global"]
    s.release(1); assert s.acquire(2) is None
    with pytest.raises(RuntimeError): s.release(99)
    s = AISlots(5, per_user=2); peak, lock = [], threading.Lock()
    def work(i):
        if s.acquire(i % 4) is None:
            with lock: peak.append((s.active(), s._active[i % 4]))
            s.release(i % 4)
    with ThreadPoolExecutor(16) as pool: list(pool.map(work, range(4000)))
    assert s.active() == 0 and not s._active and max(p[0] for p in peak) <= 5 and max(p[1] for p in peak) <= 2

# ---------------------------------------------------------------- 2. Private registration

def observe(client, ext, name, email):
    """Everything a stranger without access to the mailbox can see after registering."""
    client.cookies.clear(); seen = []
    def note(r): seen.append((r.status_code, {k: v for k, v in r.json().items() if k != "user_id"}, sorted(r.json()), sorted(r.headers)))
    note(register(client, name, email)); note(register(client, name, "unrelated@example.com"))
    note(login(client, name)); note(client.get("/me")); note(client.get("/profile")); note(client.post("/resend-verification"))
    note(client.post("/verify-email", json={"token": "guess"})); note(client.post("/forgot-password", json={"email": email}))
    api.limiter.reset(); return seen

def test_email_ownership_is_not_observable(client, ext, new_user):
    new_user("verified", profile=False, scraped=False); register(client, "pending", "pending@example.com"); api.limiter.reset()
    fresh = observe(client, ext, "probe1", "nobody@example.com")
    assert fresh == observe(client, ext, "probe2", "verified@example.com") == observe(client, ext, "probe3", "VERIFIED@example.com")
    assert fresh == observe(client, ext, "probe4", "pending@example.com")
    assert fresh[0][0] == 201 and fresh[1][0] == 409 and fresh[1][1] == {"detail": "Username is already taken"}

def test_owner_is_notified_without_a_token(client, ext, new_user):
    owner = new_user("owner", profile=False, scraped=False); n = len(ext.emails)
    assert register(client, "stranger", "Owner@Example.com").status_code == 201
    mail = ext.emails[n]; assert len(ext.emails) == n + 1 and mail["subject"] == "You already have an account"
    assert "token=" not in mail["text"] and "stranger" not in mail["text"]
    assert owner.get("/me").json()["email_verified"] is True and login(owner, "owner").status_code == 200

def test_only_one_account_per_email_can_verify(client, ext):
    register(client, "usera", "same@example.com"); register(client, "userb", "same@example.com")
    ids = {}
    for name in ("usera", "userb"): login(client, name); ids[name] = client.get("/me").json()["user_id"]
    from utils.auth import verify_email
    jobs = [(ext.token(0), ids["usera"]), (ext.token(1), ids["userb"])]
    with ThreadPoolExecutor(2) as pool: assert sorted(pool.map(lambda j: verify_email(*j), jobs)) == [False, True]

def test_reset_targets_verified_account_only(client, ext, new_user):
    owner = new_user("owner", profile=False, scraped=False); register(client, "stranger", "owner@example.com")
    client.post("/forgot-password", json={"email": "owner@example.com"})
    r = client.post("/reset-password", json={"token": ext.token(), "new_password": NEW_PW})
    assert r.json()["username"] == "owner" and owner.get("/me").status_code == 401
    assert login(client, "stranger").status_code == 200 and client.get("/me").json()["email_verified"] is False

def test_reset_cannot_create_second_verified_account(client, ext, new_user, db):
    register(client, "early", "owner@example.com"); client.post("/forgot-password", json={"email": "owner@example.com"}); token = ext.token()
    register(client, "owner2", "owner@example.com"); login(client, "owner2")
    assert client.post("/verify-email", json={"token": ext.token()}).status_code == 200
    assert client.post("/reset-password", json={"token": token, "new_password": NEW_PW}).status_code == 400
    assert login(client, "early").status_code == 200  # rolled back: the old password still works
    assert db("select count(*) from users where email_verified")[0][0] == 1

def test_registration_cannot_flood_a_mailbox(client, ext):
    for i in range(14): api.limiter.reset(); assert register(client, f"flood{i}", "target@example.com").status_code == 201
    assert len(ext.emails) == tokens.MAX_PER_EMAIL
    register(client, "another", "other@example.com"); assert ext.emails[-1]["to"] == ["other@example.com"]

def test_unmigrated_database_refuses_everyone(client, db):
    register(client); db("drop index idx_users_verified_email")
    assert register(client, "new1", "tester@example.com").status_code == register(client, "new2", "free@example.com").status_code == 503

# ---------------------------------------------------------------- 3. Settings

PROD = {"APP_ENV": "production", "CORS_ORIGINS": "https://app.example.com", "FRONTEND_URL": "https://app.example.com", "SESSION_COOKIE_SECURE": "true"}

def test_valid_settings():
    dev = load_security_settings({}); assert not dev.production and not dev.cookie_secure and "http://localhost:5173" in dev.origins
    prod = load_security_settings(PROD); assert prod.production and prod.cookie_secure and prod.origins == ("https://app.example.com",)
    assert load_security_settings({k: v for k, v in PROD.items() if k != "SESSION_COOKIE_SECURE"}).cookie_secure

@pytest.mark.parametrize("change", [{"SESSION_COOKIE_SECURE": "false"}, {"SESSION_COOKIE_SECURE": "yes"}, {"CORS_ORIGINS": ""}, {"CORS_ORIGINS": "http://app.example.com"},
    {"CORS_ORIGINS": "https://app.example.com,http://localhost:5173"}, {"CORS_ORIGINS": "https://localhost"}, {"CORS_ORIGINS": "*"}, {"CORS_ORIGINS": "https://*.example.com"},
    {"CORS_ORIGINS": "https://app.example.com/path"}, {"FRONTEND_URL": ""}, {"FRONTEND_URL": "http://app.example.com"}, {"APP_ENV": "prod"},
    {"SESSION_COOKIE_SAMESITE": "bogus"}, {"AI_MAX_CONCURRENCY": "0"}, {"AI_MAX_CONCURRENCY": "many"}])
def test_unsafe_production_settings_rejected(change):
    with pytest.raises(ConfigurationError): load_security_settings({**PROD, **change})

@pytest.mark.parametrize("env", [{"CORS_ORIGINS": "https://app.example.com"}, {"FRONTEND_URL": "https://app.example.com"}, {"SESSION_COOKIE_SAMESITE": "none"}, {"CORS_ORIGINS": "http://localhost.evil.test"}])
def test_forgotten_production_flag_is_caught(env):
    with pytest.raises(ConfigurationError): load_security_settings(env)

@pytest.mark.parametrize("change,starts", [({}, True), ({"SESSION_COOKIE_SECURE": "false"}, False), ({"APP_ENV": ""}, False)])
def test_real_startup(change, starts):
    code = "import api; from fastapi import Response; print('started', api.cookie_secure)"
    r = subprocess.run([sys.executable, "-c", code], cwd=REPO, env={**os.environ, **PROD, **change}, capture_output=True, text=True, timeout=60)
    assert (r.returncode == 0) is starts and (("started True" in r.stdout) if starts else ("ConfigurationError" in r.stderr))

def test_cookie_flags(client, monkeypatch):
    register(client); assert "secure" not in login(client).headers["set-cookie"].lower()
    monkeypatch.setattr(api, "cookie_secure", True)
    cookie = login(client).headers["set-cookie"].lower(); assert "secure" in cookie and "httponly" in cookie

# ---------------------------------------------------------------- 4. Lockout recovery

@pytest.fixture
def address(monkeypatch):
    """Choose the client address; the per-minute limit is tested elsewhere."""
    current = {"ip": "10.0.0.1"}
    monkeypatch.setattr(api, "get_remote_address", lambda request: current["ip"])
    for name in ("api.login", "api.forgot_password", "api.reset_user_password"):
        for limit in api.limiter._route_limits[name]: monkeypatch.setattr(limit, "key_func", lambda request: os.urandom(8).hex())
    return current

def attack(username="tester", failures=200):
    for _ in range(failures): api.limiter.limiter.hit(api.FAILED_PER_ACCOUNT, "login-account", username)

def reset(client, ext, email="tester@example.com", pw=NEW_PW):
    client.post("/forgot-password", json={"email": email})
    return client.post("/reset-password", json={"token": ext.token(), "new_password": pw})

def test_owner_recovers_from_distributed_lockout(client, ext, address):
    register(client); attack(); address["ip"] = "203.0.113.5"
    r = login(client); assert r.status_code == 429 and "reset your password" in r.json()["detail"]
    assert reset(client, ext).status_code == 200
    address["ip"] = "198.51.100.9"; assert login(client, pw=NEW_PW).status_code == 429  # attackers elsewhere stay blocked
    address["ip"] = "203.0.113.5"; assert login(client, "TESTER", NEW_PW).status_code == 200 and client.get("/me").status_code == 200
    assert login(client, pw=NEW_PW).status_code == 429  # one sign-in per reset

def test_recovery_keeps_per_address_limit(client, ext, address):
    register(client); attack(); reset(client, ext)
    codes = [login(client, pw="wrong").status_code for _ in range(22)]
    assert codes == [401] * 20 + [429] * 2 and login(client, pw=NEW_PW).status_code == 429

def test_recovery_after_own_failures(client, ext, address):
    register(client); assert [login(client, pw="wrong").status_code for _ in range(21)][-1] == 429
    reset(client, ext); assert login(client, pw=NEW_PW).status_code == 200

def test_recovery_is_per_account_and_needs_a_valid_token(client, ext, address):
    register(client); register(client, "other"); attack(); attack("other")
    assert client.post("/reset-password", json={"token": "bad", "new_password": NEW_PW}).status_code == 400
    client.post("/forgot-password", json={"email": "tester@example.com"}); assert login(client).status_code == 429
    reset(client, ext); assert login(client, "other").status_code == 429 and login(client, pw=NEW_PW).status_code == 200

def test_recovery_window_expires(client, ext, address, monkeypatch):
    from limits import parse
    monkeypatch.setattr(api, "RECOVERY_WINDOW", parse("1/1 second")); register(client); attack(); reset(client, ext)
    threading.Event().wait(2.1); assert login(client, pw=NEW_PW).status_code == 429

def test_lockout_answer_does_not_reveal_username(client, address):
    register(client); attack(); attack("missing")
    a, b = login(client), login(client, "missing"); assert (a.status_code, a.json()) == (b.status_code, b.json()) == (429, a.json())

def test_existing_session_survives_lockout(client, address):
    register(client); login(client); attack(); assert client.get("/me").status_code == 200
