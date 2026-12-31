from utils.database import get_connection
from utils.errors import ConflictError
from psycopg.rows import dict_row
from datetime import datetime
from zoneinfo import ZoneInfo

MAX_UPCOMING_EVENTS = 100

# Same type, date and title (ignoring case). Two different non-empty descriptions
# are kept apart, because they can be separate interviews on the same day.
FIND_DUPLICATE = """
    SELECT event_id, description FROM career_events
    WHERE user_id = %(user_id)s AND status = 'upcoming'
    AND event_type = %(event_type)s AND event_date = %(event_date)s
    AND lower(title) = lower(%(title)s)
    AND (coalesce(description, '') = '' OR coalesce(%(description)s::text, '') = ''
         OR lower(description) = lower(%(description)s::text))
    AND event_id IS DISTINCT FROM %(exclude_id)s::bigint
    ORDER BY event_id LIMIT 1
"""


def _lock_user(cur, user_id):
    # Serialize event changes for the same user so duplicate checks are reliable.
    cur.execute("SELECT user_id FROM users WHERE user_id = %s FOR UPDATE", (user_id,))


def create_career_event(user_id, title, event_type,
                        event_date, description=None):

    event = {"user_id": user_id, "title": title, "event_type": event_type,
             "event_date": event_date, "description": description, "exclude_id": None}

    with get_connection() as conn:
        with conn.cursor() as cur:
            _lock_user(cur, user_id)
            cur.execute(FIND_DUPLICATE, event)
            existing = cur.fetchone()
            if existing:
                if description and not existing[1]:
                    cur.execute("UPDATE career_events SET description = %s WHERE event_id = %s",
                                (description, existing[0]))
                return existing[0]
            cur.execute("""
                SELECT count(*) FROM career_events
                WHERE user_id = %s AND status = 'upcoming' AND event_date >= CURRENT_DATE - 1
            """, (user_id,))
            if cur.fetchone()[0] >= MAX_UPCOMING_EVENTS:
                raise ConflictError("You have too many upcoming events. Complete or cancel some first.")
            cur.execute("""
                INSERT INTO career_events
                (user_id, title, event_type, event_date, description)
                VALUES (%(user_id)s, %(title)s, %(event_type)s, %(event_date)s, %(description)s)
                RETURNING event_id;
            """, event)

            event_id = cur.fetchone()[0]

    return event_id


def get_events(user_id, timezone="UTC", status="upcoming", include_past=False, limit=None):
    """status=None returns every status."""
    today = datetime.now(ZoneInfo(timezone)).date()

    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT *
                FROM career_events
                WHERE user_id = %s
                AND (%s::text IS NULL OR status = %s)
                AND (%s OR event_date >= %s)
                ORDER BY event_date ASC, event_id ASC
                LIMIT %s;
            """, (user_id, status, status, include_past, today, limit))

            result = cur.fetchall()

    return result


def get_upcoming_events(user_id, timezone="UTC", limit=None):
    return get_events(user_id, timezone, limit=limit)


def update_event_status(user_id, event_id, status):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            _lock_user(cur, user_id)
            cur.execute("SELECT * FROM career_events WHERE event_id = %s AND user_id = %s",
                        (event_id, user_id))
            event = cur.fetchone()
            if event is None:
                return False
            if status == "upcoming" and event["status"] != "upcoming":
                cur.execute(FIND_DUPLICATE, {**event, "exclude_id": event_id})
                if cur.fetchone():
                    raise ConflictError("The same upcoming event already exists.")
            cur.execute("UPDATE career_events SET status = %s WHERE event_id = %s", (status, event_id))
            return True
