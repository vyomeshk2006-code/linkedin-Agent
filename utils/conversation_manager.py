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