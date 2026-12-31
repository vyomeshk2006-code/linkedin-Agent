import json
from datetime import date

from tools.claude_client import ask_claude


def extract_career_event(user_message, current_date, timezone):

    system_prompt = """
    You are a career event extraction assistant.

    Identify explicitly mentioned upcoming career events.

    Supported event types:
    - interview
    - application_deadline
    - assessment
    - career_event

    Resolve relative dates using the supplied current date
    and timezone.

    Do not invent dates or events.
    Do not extract hypothetical or cancelled events.
    If the event or its date is unclear, return null.

    Return only a valid JSON object or null.
    Do not include Markdown or explanations.
    """

    prompt = f"""
    Current date: {current_date}
    Timezone: {timezone}

    User message:
    {json.dumps(user_message)}

    Extract the event using these JSON fields:

    - title
    - event_type
    - event_date (YYYY-MM-DD)
    - description

    Return null if no clear upcoming career event is mentioned.
    """

    response = ask_claude(
        prompt,
        system_prompt=system_prompt
    )

    event = json.loads(response)

    if event is None:
        return None

    if not isinstance(event, dict):
        raise ValueError("Invalid event format")

    required_fields = [
        "title",
        "event_type",
        "event_date",
        "description"
    ]

    for field in required_fields:
        if field not in event:
            raise ValueError(f"Missing event field: {field}")

    event_date = date.fromisoformat(event["event_date"])

    if event_date < date.fromisoformat(current_date):
        return None

    return event