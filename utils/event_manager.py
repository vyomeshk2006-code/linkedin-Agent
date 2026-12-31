from utils.database import get_connection
from psycopg.rows import dict_row
from datetime import datetime
from zoneinfo import ZoneInfo

def create_career_event(user_id, title, event_type,
                        event_date, description=None):

    with get_connection() as conn:
        with conn.cursor() as cur:
            # Serialize confirmations for the same user to make retries idempotent.
            cur.execute("SELECT user_id FROM users WHERE user_id = %s FOR UPDATE", (user_id,))
            cur.execute("""
                SELECT event_id FROM career_events
                WHERE user_id = %s AND title = %s AND event_type = %s
                AND event_date = %s AND description IS NOT DISTINCT FROM %s
                AND status = 'upcoming' ORDER BY event_id LIMIT 1
            """, (user_id, title, event_type, event_date, description))
            existing = cur.fetchone()
            if existing:
                return existing[0]
            cur.execute("""
                INSERT INTO career_events
                (user_id, title, event_type, event_date, description)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING event_id;
            """, (user_id, title, event_type,
                  event_date, description))

            event_id = cur.fetchone()[0]

    return event_id

def get_upcoming_events(user_id, timezone="UTC"):

    today = datetime.now(ZoneInfo(timezone)).date()

    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT *
                FROM career_events
                WHERE user_id = %s
                AND status = 'upcoming'
                AND event_date >= %s
                ORDER BY event_date ASC;
            """, (user_id, today))

            result = cur.fetchall()

    return result

def update_event_status(user_id, event_id, status):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE career_events
                SET status = %s
                WHERE event_id = %s
                AND user_id = %s;
            """, (status, event_id, user_id))

            return cur.rowcount > 0
