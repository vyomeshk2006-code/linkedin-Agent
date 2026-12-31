import secrets
import hashlib
from datetime import datetime, timedelta, timezone

from utils.database import get_connection

def create_session(user_id, cur=None):

    token = secrets.token_urlsafe(32)

    token_hash = hashlib.sha256(token.encode()).hexdigest()

    expires_at = datetime.now(timezone.utc) + timedelta(hours=24)

    def insert(cursor):
        cursor.execute("""
            DELETE FROM user_sessions
            WHERE user_id = %s AND expires_at <= CURRENT_TIMESTAMP;
        """, (user_id,))
        cursor.execute("""
            INSERT INTO user_sessions (user_id, token_hash, expires_at)
            VALUES (%s, %s, %s);
        """, (user_id, token_hash, expires_at))

    if cur is not None:
        insert(cur)
    else:
        with get_connection() as conn:
            with conn.cursor() as cursor:
                insert(cursor)

    return token

def get_session_user(token):

    if not token:
        return None

    token_hash = hashlib.sha256(token.encode()).hexdigest()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT user_id
                FROM user_sessions
                WHERE token_hash = %s
                AND expires_at > CURRENT_TIMESTAMP;
            """, (token_hash,))

            result = cur.fetchone()

    if result is None:
        return None

    return result[0]

def delete_session(token):

    if not token:
        return False

    token_hash = hashlib.sha256(token.encode()).hexdigest()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                DELETE FROM user_sessions
                WHERE token_hash = %s;
            """, (token_hash,))

            return cur.rowcount > 0
