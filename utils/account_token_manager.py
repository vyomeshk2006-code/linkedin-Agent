import secrets
import hashlib

from datetime import datetime, timedelta, timezone
from utils.database import get_connection


def hash_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_account_token(user_id, purpose):

    if purpose not in ("email_verification", "password_reset"):
        raise ValueError("Invalid token purpose")

    token = secrets.token_urlsafe(32)

    token_hash = hash_token(token)

    if purpose == "email_verification":
        expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
    else:
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=30)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO account_tokens
                (user_id, token_hash, purpose, expires_at)
                VALUES (%s, %s, %s, %s);
            """, (user_id, token_hash, purpose, expires_at))

    return token


def validate_account_token(token, purpose):

    if not token:
        return None

    token_hash = hash_token(token)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT user_id
                FROM account_tokens
                WHERE token_hash = %s
                AND purpose = %s
                AND expires_at > CURRENT_TIMESTAMP
                AND used_at IS NULL;
            """, (token_hash, purpose))

            result = cur.fetchone()

    if result is None:
        return None

    return result[0]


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