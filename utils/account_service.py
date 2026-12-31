import os

from utils.database import get_connection
from utils.account_token_manager import create_account_token
from tools.email_client import send_email


def request_email_verification(user_id):

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT email, email_verified
                FROM users
                WHERE user_id = %s;
            """, (user_id,))

            result = cur.fetchone()

    if result is None:
        return False

    email, email_verified = result

    if email_verified:
        return False

    frontend_url = os.getenv("FRONTEND_URL", "").rstrip("/")

    if not frontend_url:
        raise ValueError("FRONTEND_URL is not configured")

    token = create_account_token(
        user_id, "email_verification", throttle=True
    )
    if token is None:
        return False

    verification_link = (
        f"{frontend_url}/verify-email?token={token}"
    )

    message = (
        "Welcome to LinkedIn Career Agent!\n\n"
        "Verify your email using the following link:\n"
        f"{verification_link}\n\n"
        "This link expires in 24 hours."
    )

    send_email(
        email,
        "Verify your email",
        message
    )

    return True


def request_password_reset(email):

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT user_id
                FROM users
                WHERE email = %s
                AND email_verified = TRUE;
            """, (email,))

            result = cur.fetchone()

    if result is None:
        return

    user_id = result[0]

    frontend_url = os.getenv("FRONTEND_URL", "").rstrip("/")

    if not frontend_url:
        raise ValueError("FRONTEND_URL is not configured")

    token = create_account_token(
        user_id, "password_reset", throttle=True
    )
    if token is None:
        return

    reset_link = (
        f"{frontend_url}/reset-password?token={token}"
    )

    message = (
        "We received a password reset request.\n\n"
        f"Reset your password here:\n{reset_link}\n\n"
        "This link expires in 30 minutes.\n"
        "Ignore this email if you did not request it."
    )

    send_email(
        email,
        "Reset your password",
        message
    )
    
