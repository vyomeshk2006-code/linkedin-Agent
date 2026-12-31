from datetime import datetime
from zoneinfo import ZoneInfo

from utils.profile_manager import get_user_profile
from utils.conversation_manager import get_conversation
from utils.message_manager import get_conversation_history
from utils.event_manager import get_upcoming_events

MAX_CONTEXT_EVENTS = 10
MAX_EVENT_DESCRIPTION = 500
RECENT_MESSAGES = 20


def build_initial_context(user_id, feature, task_input, profile=None):
    profile = (get_user_profile(user_id) if profile is None else profile) or {}
    timezone = profile.get("timezone") or "UTC"
    today = datetime.now(ZoneInfo(timezone)).date()
    events = get_upcoming_events(user_id, timezone, limit=MAX_CONTEXT_EVENTS)
    return {
        "current_date": today.isoformat(),
        "timezone": timezone,
        "target_role": profile.get("target_role"),
        "target_market": profile.get("target_market"),
        "profile_data": profile.get("profile_data"),
        "feature": feature,
        "task_input": task_input,
        "summary": None,
        "upcoming_events": [
            {"event_id": event["event_id"], "title": event["title"],
             "event_type": event["event_type"], "event_date": event["event_date"].isoformat(),
             "description": (event["description"] or "")[:MAX_EVENT_DESCRIPTION] or None,
             "days_remaining": (event["event_date"] - today).days}
            for event in events
        ],
        "conversation_history": [],
    }


def build_context(user_id, conversation_id):
    conversation = get_conversation(user_id, conversation_id)
    if conversation is None:
        return None
    context = build_initial_context(user_id, conversation["feature"], conversation["task_input"])
    timezone = ZoneInfo(context["timezone"])
    history = get_conversation_history(user_id, conversation_id, include_timestamps=True, limit=RECENT_MESSAGES)
    context["conversation_history"] = [
        {"role": message["role"],
         # Only user messages are stamped, so Claude does not learn to write the stamp itself.
         "content": (f"[Sent at: {message['created_at'].astimezone(timezone).isoformat()}]\n"
                     if message["role"] == "user" else "") + message["content"]}
        for message in history
    ]
    context["summary"] = conversation.get("summary")
    # Internal optimistic concurrency marker; removed before sending context to Claude.
    context["_updated_at"] = conversation["updated_at"]
    return context
