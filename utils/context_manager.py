from datetime import datetime
from zoneinfo import ZoneInfo

from utils.profile_manager import get_user_profile
from utils.conversation_manager import get_conversation
from utils.message_manager import get_conversation_history
from utils.event_manager import get_upcoming_events


def build_context(user_id, conversation_id):

    conversation = get_conversation(user_id, conversation_id)

    if conversation is None:
        return None

    profile = get_user_profile(user_id)

    if profile is None:
        profile = {}

    timezone = profile.get("timezone") or "UTC"

    current_date = datetime.now(ZoneInfo(timezone)).date()

    history = get_conversation_history(
        user_id,
        conversation_id,
        include_timestamps=True
    )

    history = history[-10:]

    formatted_history = []

    for message in history:

        timestamp = message["created_at"].astimezone(
            ZoneInfo(timezone)
        ).isoformat()

        formatted_history.append({
            "role": message["role"],
            "content": f"[Sent at: {timestamp}]\n{message['content']}"
        })

    events = get_upcoming_events(user_id, timezone)

    formatted_events = []

    for event in events:

        formatted_events.append({
            "event_id": event["event_id"],
            "title": event["title"],
            "event_type": event["event_type"],
            "event_date": event["event_date"].isoformat(),
            "description": event["description"],
            "days_remaining": (
                event["event_date"] - current_date
            ).days
        })

    context = {
        "current_date": current_date.isoformat(),
        "timezone": timezone,
        "target_role": profile.get("target_role"),
        "target_market": profile.get("target_market"),
        "profile_data": profile.get("profile_data"),
        "feature": conversation["feature"],
        "task_input": conversation["task_input"],
        "summary": conversation["summary"],
        "upcoming_events": formatted_events,
        "conversation_history": formatted_history
    }

    return context