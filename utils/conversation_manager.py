from utils.database import get_connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def create_conversation(user_id, feature, title=None, task_input=None):

    if task_input is None:
        task_input = {}

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO conversations
                (user_id, feature, title, task_input)
                VALUES (%s, %s, %s, %s)
                RETURNING conversation_id;
            """, (user_id, feature, title, Jsonb(task_input)))

            conversation_id = cur.fetchone()[0]

    return conversation_id

def get_conversation(user_id, conversation_id):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT *
                FROM conversations
                WHERE conversation_id = %s
                AND user_id = %s;
            """, (conversation_id, user_id))
            result = cur.fetchone()

    return result

def get_user_conversations(user_id):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT conversation_id, feature, title,
                       created_at, updated_at
                FROM conversations
                WHERE user_id = %s
                ORDER BY updated_at DESC, conversation_id DESC;
            """, (user_id,))

            result = cur.fetchall()

    return result


def create_conversation_with_exchange(user_id, feature, title, task_input, user_message, assistant_message):
    """Persist a new conversation and its initial exchange atomically."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO conversations (user_id, feature, title, task_input)
                VALUES (%s, %s, %s, %s) RETURNING conversation_id
            """, (user_id, feature, title, Jsonb(task_input)))
            conversation_id = cur.fetchone()[0]
            cur.execute("""
                INSERT INTO messages (conversation_id, role, content)
                VALUES (%s, 'user', %s), (%s, 'assistant', %s)
            """, (conversation_id, user_message, conversation_id, assistant_message))
    return conversation_id


def append_exchange(user_id, conversation_id, expected_updated_at, user_message, assistant_message):
    """Reject stale results from concurrent follow-ups; never save half an exchange."""
    from utils.errors import ConflictError
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT updated_at FROM conversations
                WHERE conversation_id = %s AND user_id = %s FOR UPDATE
            """, (conversation_id, user_id))
            row = cur.fetchone()
            if row is None:
                return False
            if row[0] != expected_updated_at:
                raise ConflictError("Conversation changed. Reload it and retry your message.")
            cur.execute("""
                INSERT INTO messages (conversation_id, role, content)
                VALUES (%s, 'user', %s), (%s, 'assistant', %s)
            """, (conversation_id, user_message, conversation_id, assistant_message))
            cur.execute("""
                UPDATE conversations SET updated_at = clock_timestamp()
                WHERE conversation_id = %s AND user_id = %s
            """, (conversation_id, user_id))
    return True
