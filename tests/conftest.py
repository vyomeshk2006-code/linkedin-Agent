"""Shared test harness: real app + real PostgreSQL; only provider HTTP/SDK calls are faked."""
import os, re, socket, time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import psycopg, pytest, requests
from psycopg import sql
from psycopg.conninfo import make_conninfo

import api
import tools.claude_client as cc
from fastapi.testclient import TestClient
from utils import account_token_manager as tokens, database

REPO = Path(__file__).parents[1]

PW = "Local-only-testing-password!"
URL = "https://www.linkedin.com/in/sample/"
_connect = socket.socket.connect


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    def guard(self, addr):
        if isinstance(addr, tuple) and addr[0] not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"Blocked outbound connection to {addr}")
        return _connect(self, addr)
    monkeypatch.setattr(socket.socket, "connect", guard)
    for k, v in {"ANTHROPIC_API_KEY": "fake", "APIFY_API_KEY": "fake", "JSEARCH_API_KEY": "fake",
                 "RESEND_API_KEY": "fake", "EMAIL_FROM": "a@example.com",
                 "FRONTEND_URL": "http://localhost:5173"}.items():
        monkeypatch.setenv(k, v)
    api.limiter.reset()


@pytest.fixture
def db(monkeypatch):
    dsn = os.getenv("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TEST_DATABASE_URL for real PostgreSQL testing")
    name = "audit_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        test = make_conninfo(dsn, options=f"-csearch_path={name}")
        with psycopg.connect(test, autocommit=True) as c:
            c.execute((REPO / "database/schema.sql").read_text())
        monkeypatch.setenv("DATABASE_URL", test)
        monkeypatch.delenv("DB_SSLMODE", raising=False)
        def q(query, args=()):
            with psycopg.connect(test, autocommit=True) as c:
                cur = c.execute(query, args)
                return cur.fetchall() if cur.description else cur.rowcount
        q.dsn = test
        yield q
        database.close_pool()
        admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


class Resp:
    def __init__(self, body, status=200): self.body, self.status_code = body, status
    def raise_for_status(self):
        if self.status_code >= 400: raise requests.HTTPError(str(self.status_code))
    def json(self):
        if isinstance(self.body, Exception): raise self.body
        return self.body


@pytest.fixture
def ext(monkeypatch):
    """Fakes at the provider boundary. Mutate attributes to change behaviour."""
    e = SimpleNamespace(claude=[], apify=[], jsearch=[], emails=[], text="AI answer", stop="end_turn",
                        claude_error=None, claude_hook=None, apify_hook=None, jobs=None, jsearch_resp=None,
                        profile={"fullName": "Sample User", "headline": "CS student", "skills": ["Python"]},
                        posts=[{"content": "I built a compiler"}], mail_status=200)
    e.jobs = [{"job_id": "1", "job_title": "SWE Intern", "employer_name": "RealCo", "job_city": "Tampa",
               "job_apply_link": "https://realco.example/apply/1", "job_description": "Python"}]

    class FakeAnthropic:
        def __init__(self, **kw): self.messages = self
        def create(self, **kw):
            e.claude.append(kw)
            if e.claude_hook: e.claude_hook(kw)
            if e.claude_error: raise e.claude_error
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=e.text)], stop_reason=e.stop)
    monkeypatch.setattr(cc, "Anthropic", FakeAnthropic)

    def apify(method, url, **kw):
        e.apify.append((method, url, kw.get("json")))
        if e.apify_hook:
            r = e.apify_hook(method, url)
            if r is not None: return r
        kind = "profile" if "enrichment" in url or "ds-profile" in url else "posts"
        if method == "POST":
            return Resp({"data": {"id": "run-" + kind, "status": "SUCCEEDED", "defaultDatasetId": "ds-" + kind}})
        return Resp([dict(e.profile)] if kind == "profile" and e.profile is not None else e.posts if kind == "posts" else [])
    monkeypatch.setattr(requests, "request", apify)
    monkeypatch.setattr("tools.apify_scraper.time", SimpleNamespace(sleep=lambda s: None, monotonic=time.monotonic))

    def jget(url, **kw):
        e.jsearch.append(kw["params"])
        return e.jsearch_resp or Resp({"status": "OK", "data": {"jobs": e.jobs}})
    monkeypatch.setattr(requests, "get", jget)

    def mail(url, **kw):
        e.emails.append(kw["json"]); return Resp({"id": "x"}, e.mail_status)
    monkeypatch.setattr(requests, "post", mail)
    e.token = lambda i=-1: re.search(r"token=(\S+)", e.emails[i]["text"]).group(1)
    return e


def register(client, name="tester", email=None, pw=PW):
    return client.post("/register", json={"full_name": "T", "username": name, "email": email or f"{name}@example.com", "password": pw})


def login(client, name="tester", pw=PW):
    return client.post("/login", json={"username": name, "password": pw})


@pytest.fixture
def client(db, ext):
    with TestClient(api.app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def new_user(client):
    """Factory: registered, verified and logged in through HTTP; own cookie jar."""
    made = []
    def make(name="tester", profile=True, scraped=True):
        c = TestClient(api.app, raise_server_exceptions=False)
        r = register(c, name); assert r.status_code == 201, r.text
        c.uid = r.json()["user_id"]
        assert login(c, name).status_code == 200
        assert c.post("/verify-email", json={"token": tokens.create_account_token(c.uid, "email_verification")}).status_code == 200
        if profile:
            assert c.put("/profile", json={"linkedin_url": URL, "target_role": "SWE", "target_market": "United States"}).status_code == 200
        if scraped:
            from utils.profile_manager import save_scraped_profile
            save_scraped_profile(c.uid, {"fullName": "Sample User", "skills": ["Python"], "posts": []}, URL)
        api.limiter.reset(); made.append(c)
        return c
    yield make
    for c in made: c.close()
