import secrets
import hashlib

from datetime import datetime, timedelta, timezone
from utils.database import get_connection

MAX_PER_ACCOUNT = 3
MAX_PER_EMAIL = 10


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_account_token(user_id, purpose, *, throttle=False):
    """With throttle, return None once an account or email address reaches its hourly limit."""

    if purpose not in ("email_verification", "password_reset"):
        raise ValueError("Invalid token purpose")

    token = secrets.token_urlsafe(32)

    token_hash = hash_token(token)

    ttl = timedelta(hours=24) if purpose == "email_verification" else timedelta(minutes=30)
    expires_at = datetime.now(timezone.utc) + ttl

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM users WHERE user_id = %s FOR UPDATE", (user_id,))
            if cur.fetchone() is None:
                return None
            if throttle:
                cur.execute("""
                    SELECT count(*) FROM account_tokens
                    WHERE user_id = %s AND purpose = %s AND expires_at > %s
                """, (user_id, purpose, expires_at - timedelta(hours=1)))
                if cur.fetchone()[0] >= MAX_PER_ACCOUNT:
                    return None
                # Several unverified accounts can share an address, so also limit the address
                # itself. The lock makes simultaneous requests for it count each other.
                cur.execute("""
                    SELECT pg_advisory_xact_lock(hashtextextended(lower(email), 0))
                    FROM users WHERE user_id = %s
                """, (user_id,))
                cur.execute("""
                    SELECT count(*) FROM account_tokens t JOIN users u USING (user_id)
                    WHERE lower(u.email) = (SELECT lower(email) FROM users WHERE user_id = %s)
                    AND t.purpose = %s AND t.expires_at > %s
                """, (user_id, purpose, expires_at - timedelta(hours=1)))
                if cur.fetchone()[0] >= MAX_PER_EMAIL:
                    return None
            cur.execute("""
                DELETE FROM account_tokens
                WHERE user_id = %s AND expires_at < CURRENT_TIMESTAMP - interval '1 day'
            """, (user_id,))
            cur.execute("""
                INSERT INTO account_tokens
                (user_id, token_hash, purpose, expires_at)
                VALUES (%s, %s, %s, %s);
            """, (user_id, token_hash, purpose, expires_at))

    return token


def delete_account_token(token):
    with get_connection() as conn:
        conn.execute("DELETE FROM account_tokens WHERE token_hash = %s", (hash_token(token),))


def consume_account_token(cur, token, purpose):

    if not token:
        return None

    token_hash = hash_token(token)

    cur.execute("""
        UPDATE account_tokens
        SET used_at = CURRENT_TIMESTAMP
        WHERE token_hash = %s
        AND purpose = %s
        AND expires_at > CURRENT_TIMESTAMP
        AND used_at IS NULL
        RETURNING user_id;
    """, (token_hash, purpose))

    result = cur.fetchone()

    if result is None:
        return None

    return result[0]


def lock_token_user(cur, token, purpose):
    """Acquire the user lock before changing any account tokens."""
    if not token:
        return None
    cur.execute("""
        SELECT u.user_id FROM users u JOIN account_tokens t USING (user_id)
        WHERE t.token_hash = %s AND t.purpose = %s
          AND t.expires_at > CURRENT_TIMESTAMP AND t.used_at IS NULL
        FOR UPDATE OF u
    """, (hash_token(token), purpose))
    row = cur.fetchone()
    return row[0] if row else None
