from utils.database import get_connection
from psycopg.errors import UniqueViolation
from utils.errors import ConfigurationError
from utils.account_token_manager import consume_account_token, lock_token_user

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
import secrets
from utils.session_manager import create_session

ph = PasswordHasher()

def hash_password(password):
    return ph.hash(password)

DUMMY_HASH = hash_password(secrets.token_urlsafe(32))

def verify_password(password, password_hash):
    try:
        return ph.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
    
def register_user(full_name, username, email, password):
    """Return the new user id, or None when the username is taken.

    An email that is already registered is accepted here, because every later step looks
    the same to the caller. Only one account per email can ever become verified.
    """
    password_hash = hash_password(password)

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                # Older databases reject repeated emails, which would reveal them. Refuse everyone instead.
                cur.execute("SELECT to_regclass('idx_users_verified_email')")
                if cur.fetchone()[0] is None:
                    raise ConfigurationError("Apply database/migrations/002_private_email_registration.sql")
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

def authenticate_session(username, password):
    with get_connection() as conn:
        with conn.cursor() as cur:
            # An exact match wins if an older database holds names differing only by case.
            cur.execute("""
                SELECT user_id, password_hash FROM users
                WHERE lower(username) = lower(%s)
                ORDER BY (username = %s) DESC, user_id LIMIT 1
            """, (username, username))
            row = cur.fetchone()

    # Always verify a hash, so response time does not reveal whether the username exists.
    valid = verify_password(password, row[1] if row else DUMMY_HASH)
    if row is None or not valid:
        return None

    # Recheck under a lock, so a concurrent password reset cannot leave a session behind.
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT password_hash FROM users WHERE user_id = %s FOR UPDATE", (row[0],))
            current = cur.fetchone()
            if current is None or current[0] != row[1]:
                return None
            return row[0], create_session(row[0], cur=cur)


def verify_email(token, expected_user_id=None):
    """expected_user_id stops a link from activating an account its reader did not create."""

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:

                token_user = lock_token_user(cur, token, "email_verification")
                if token_user is None or expected_user_id not in (None, token_user):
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
    except UniqueViolation:
        # Another account already verified this email.
        return False

    return True

def reset_password(token, new_password):
    """Return the account's username, or None when the token is not usable."""

    if not 15 <= len(new_password) <= 128:
        raise ValueError("Invalid password length")

    password_hash = hash_password(new_password)

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:

                if lock_token_user(cur, token, "password_reset") is None:
                    return None
                user_id = consume_account_token(
                    cur, token, "password_reset"
                )

                if user_id is None:
                    return None

                cur.execute("""
                    UPDATE users
                    SET password_hash = %s,
                        -- The reset link was sent to this address, which proves ownership.
                        email_verified = TRUE
                    WHERE user_id = %s
                    RETURNING username;
                """, (password_hash, user_id))

                row = cur.fetchone()
                if row is None:
                    raise RuntimeError("Password update failed")
                username = row[0]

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
    except UniqueViolation:
        # Another account already verified this email.
        return None

    return username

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

