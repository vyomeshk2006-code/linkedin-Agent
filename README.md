# LinkedIn Career Agent

A FastAPI and PostgreSQL backend for LinkedIn profile optimization, job fit,
career roadmaps, live internship discovery, post drafting, career discovery,
conversation memory, and optional career events.

## Local development

Use Python 3.11+ and PostgreSQL. In a virtual environment:

```sh
pip install -r requirements.txt
```

Copy `.env.example` to `.env` and fill in your own values. Keep all credentials
out of Git. For a **new, empty** PostgreSQL database, install the schema:

```sh
psql -d linkedin_agent -f database/schema.sql
```

Do not apply this baseline to an existing database. Compare its schema first, then
apply the files in `database/migrations/` in order. Back up beforehand.

```sh
python -m uvicorn api:app --reload
```

Open http://localhost:8000/docs to use Swagger. Use the same hostname for the
frontend and backend in development to avoid cookie issues. The intended React
frontend and Gmail API integration are not included yet.

## Architecture

- `api.py`: request validation, session cookies, authorization, rate limits, CORS.
- `agent/`: feature prompts and conversation orchestration.
- `tools/`: Anthropic, Apify, JSearch, and existing Resend adapters.
- `utils/`: PostgreSQL account, profile, session, conversation, and event services.
- `database/schema.sql`: fresh database baseline.
- `tests/`: backend regression and PostgreSQL integration tests.

AI-generated exchanges are committed as pairs only after generation succeeds.
Password reset consumes its token, updates credentials, and revokes sessions in
one transaction. Follow-up context uses the first exchange plus the latest twenty messages.
Explicitly confirmed events are saved separately from ordinary messages.

## API notes for the frontend

- Validation errors return 422 with a list in `detail`. Every other error returns a
  string in `detail`. A 400 may add a `code`: `PROFILE_REQUIRED`, `LINKEDIN_URL_REQUIRED`,
  `TARGET_REQUIRED`, or `COUNTRY_REQUIRED`. 429 responses, and 503 responses sent when
  the AI features are busy, include `Retry-After`.
- `PUT /profile` changes only the fields you send. Send `null` to clear the URL, role,
  or market. Changing the LinkedIn URL clears the scraped profile.
- `POST /register` gives the same 201 response whether or not the email is already
  registered, so tell the user to check their email. A 409 means only that the username
  is taken. If the email has a verified account, its owner gets a notice instead of a link.
- `POST /reset-password` returns the `username`, because the owner may not know it.
- A 429 from an AI endpoint can also mean the user already has two AI requests running.
- `POST /verify-email` requires the user to be signed in to the account being verified.
- `POST /profile/analyze` reuses a scrape less than 24 hours old. Add `?refresh=true`
  after the user edits their LinkedIn profile.
- `POST /internships/search` takes an optional two-letter `country`; without it the
  country is inferred from the target market. Take application links from `job_listings`,
  and treat anything in `unlisted_links` as unverified.
- `GET /events` accepts `status` (`upcoming`, `completed`, `cancelled`, `all`) and
  `include_past=true`. `POST /events/suggest` returns a list in `events`.

## Login protection and recovery

Failed logins are limited to 20 an hour per account and address, and 200 an hour per
account overall. An attacker using about ten or more addresses can reach the second limit
and block new logins to an account; existing sessions keep working.

To recover, the owner completes an emailed password reset, then signs in from the same
network address within 15 minutes. That permits one successful login past the
account-wide limit. Trade-offs:

- Recovery needs access to the mailbox. Nothing is remembered in the browser.
- The exemption applies to the address, so others sharing it also skip the account-wide
  limit for that time. They remain limited to 5 attempts a minute, and to 20 failures an
  hour, which restart when the reset completes.
- The account-wide count is not cleared, so other addresses stay blocked.
- Reset requests are limited too: 3 an hour per account and per requesting address. An
  attacker can use up the account's requests, but each one emails the owner a working
  link, valid for 30 minutes.
- With several workers this needs shared limiter storage.

Verification emails are limited to 3 an hour per account and 10 an hour per email address,
so nobody can flood a mailbox by registering it repeatedly. The cost is that someone who
does so can delay a real owner's verification email by up to an hour. Unverified accounts
are not removed automatically, and each one keeps its username.

## Testing

```sh
pip install -r requirements-dev.txt
python -m pytest -q
```

For the PostgreSQL integration tests, set `TEST_DATABASE_URL` to a dedicated test
database. Tests create and remove an isolated randomly named schema, and never
call paid provider APIs. Without that environment variable, DB tests are skipped.

## Deployment notes

- Set `APP_ENV=production`. The app then refuses to start unless `CORS_ORIGINS` and
  `FRONTEND_URL` are public HTTPS addresses and secure cookies are on. In development,
  which is the default, it refuses to start with a frontend that is not on localhost. Prefer a same-site deployment; cross-site cookies
  require additional configuration and may be blocked by browsers.
- Default rate-limit storage is single-process memory. For multiple instances,
  use a shared backend (e.g. Redis, install the Redis extra for limits) and
  configure `RATE_LIMIT_STORAGE_URI`. Set trusted proxy configuration correctly.
- Resend test sender only delivers to the account's permitted test recipient.
  General delivery remains unresolved pending an email provider decision.
  The email links currently target the future frontend.
- External provider errors are mapped to safe HTTP errors, but live
  integration and deployment still require verification.
- Each user can run two AI requests at once. This limit and `AI_MAX_CONCURRENCY` apply per
  process, so several workers multiply both.
- Each request to an AI feature holds a worker for as long as the providers take, which
  can be minutes. Set the proxy timeout to match, and tune `AI_MAX_CONCURRENCY`.
- The historical `main.py` and `streamlit_app.py` are legacy demos, not supported
  deployment entrypoints. Do not publish them or use them with real user data:
  their local file-based session storage is not authenticated and the Streamlit
  demo can share process-level provider keys. Their extra packages are in
  `requirements-legacy.txt`. Deploy only the FastAPI backend.

## Built by

Vyomesh Kumar — CS student at the University of South Florida.

[LinkedIn](https://www.linkedin.com/in/vyomesh-kumar-730103380/) · [GitHub](https://github.com/vyomeshk2006-code)

MIT license.
