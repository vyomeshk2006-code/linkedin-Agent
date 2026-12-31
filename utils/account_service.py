import os

import requests

from utils.database import get_connection
from utils.account_token_manager import create_account_token, delete_account_token
from tools.email_client import send_email


def _send_token_email(token, *message):
    try:
        send_email(*message)
    except (requests.HTTPError, ValueError):
        # Definitely not delivered, so do not count it towards the hourly limit.
        delete_account_token(token)
        raise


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
        "Sign in, then verify your email using the following link:\n"
        f"{verification_link}\n\n"
        "This link expires in 24 hours.\n"
        "If you did not create this account, ignore this email."
    )

    _send_token_email(
        token,
        email,
        "Verify your email",
        message
    )

    return True


def request_password_reset(email):

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT user_id, email
                FROM users
                WHERE lower(email) = lower(%s)
                ORDER BY (email = %s) DESC, user_id LIMIT 1;
            """, (email, email))

            result = cur.fetchone()

    if result is None:
        return

    # Always send to the stored address, never to the submitted one.
    user_id, email = result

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

    _send_token_email(
        token,
        email,
        "Reset your password",
        message
    )
    
