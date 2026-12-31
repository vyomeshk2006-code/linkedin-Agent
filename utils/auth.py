from utils.database import get_connection
from psycopg.errors import UniqueViolation
from utils.account_token_manager import consume_account_token, lock_token_user

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from utils.session_manager import create_session

ph = PasswordHasher()

def hash_password(password):
    return ph.hash(password)

def verify_password(password, password_hash):
    try:
        return ph.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
    
def register_user(full_name, username, email, password):
    password_hash = hash_password(password)

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO users
                    (full_name, username, email, password_hash)
                    VALUES (%s, %s, %s, %s)
                    RETURNING user_id;
                """, (full_name, username, email, password_hash))

                user_id = cur.fetchone()[0]

        return user_id

    except UniqueViolation:
        return None

def login_user(username, password):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""SELECT user_id, password_hash 
            FROM users
            WHERE username = %s;
            """,(username,))
            
            result=cur.fetchone()

    if result is None:
        return None
    else:
        user_id, password_hash= result
        if verify_password(password, password_hash):
            return user_id
        else:
            return None

def authenticate_session(username, password):
    # Serialize credential validation and session insertion with password reset.
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id, password_hash FROM users WHERE username = %s FOR UPDATE", (username,))
            row = cur.fetchone()
            if row is None or not verify_password(password, row[1]):
                return None
            return row[0], create_session(row[0], cur=cur)


def verify_email(token):

    with get_connection() as conn:
        with conn.cursor() as cur:

            if lock_token_user(cur, token, "email_verification") is None:
                return False
            user_id = consume_account_token(
                cur, token, "email_verification"
            )

            if user_id is None:
                return False

            cur.execute("""
                UPDATE users
                SET email_verified = TRUE
                WHERE user_id = %s;
            """, (user_id,))

            if cur.rowcount != 1:
                raise RuntimeError("Email verification failed")

    return True

def reset_password(token, new_password):

    if not 15 <= len(new_password) <= 128:
        raise ValueError("Invalid password length")

    password_hash = hash_password(new_password)

    with get_connection() as conn:
        with conn.cursor() as cur:

            if lock_token_user(cur, token, "password_reset") is None:
                return False
            user_id = consume_account_token(
                cur, token, "password_reset"
            )

            if user_id is None:
                return False

            cur.execute("""
                UPDATE users
                SET password_hash = %s
                WHERE user_id = %s;
            """, (password_hash, user_id))

            if cur.rowcount != 1:
                raise RuntimeError("Password update failed")

            cur.execute("""
                DELETE FROM user_sessions
                WHERE user_id = %s;
            """, (user_id,))

            cur.execute("""
                UPDATE account_tokens
                SET used_at = CURRENT_TIMESTAMP
                WHERE user_id = %s
                AND purpose = 'password_reset'
                AND used_at IS NULL;
            """, (user_id,))

    return True

def is_email_verified(user_id):

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT email_verified
                FROM users
                WHERE user_id = %s;
            """, (user_id,))

            result = cur.fetchone()

    if result is None:
        return False

    return result[0]

