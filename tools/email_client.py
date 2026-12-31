import os
import requests

from dotenv import load_dotenv

load_dotenv()


def send_email(to_email, subject, message):

    api_key = os.getenv("RESEND_API_KEY")
    sender = os.getenv("EMAIL_FROM")

    if not api_key or not sender:
        raise ValueError("Email configuration is missing")

    url = "https://api.resend.com/emails"

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    payload = {
        "from": sender,
        "to": [to_email],
        "subject": subject,
        "text": message
    }

    response = requests.post(
        url,
        headers=headers,
        json=payload,
        timeout=30
    )

    response.raise_for_status()

    return response.json()
