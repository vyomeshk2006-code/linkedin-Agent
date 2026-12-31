from utils.database import get_connection
from psycopg.rows import dict_row


def add_message(user_id, conversation_id, role, content):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO messages
                (conversation_id, role, content)
                SELECT conversation_id, %s, %s
                FROM conversations
                WHERE conversation_id = %s
                AND user_id = %s
                RETURNING message_id;
            """, (role, content, conversation_id, user_id))

            result = cur.fetchone()

            if result is None:
                return None

            cur.execute("""
                UPDATE conversations
                SET updated_at = CURRENT_TIMESTAMP
                WHERE conversation_id = %s
                AND user_id = %s;
            """, (conversation_id, user_id))

    return result[0]

def get_conversation_history(user_id, conversation_id, include_timestamps=False, limit=None):

    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            sql = """
                SELECT messages.role,
                       messages.content,
                       messages.created_at
                FROM messages
                JOIN conversations
                ON messages.conversation_id =
                   conversations.conversation_id
                WHERE conversations.user_id = %s
                AND conversations.conversation_id = %s
            """
            if limit is None:
                cur.execute(sql + " ORDER BY messages.message_id ASC", (user_id, conversation_id))
                result = cur.fetchall()
            else:
                cur.execute(sql + " ORDER BY messages.message_id DESC LIMIT %s", (user_id, conversation_id, limit))
                result = list(reversed(cur.fetchall()))

    if include_timestamps:
        return result

    return [
        {
            "role": message["role"],
            "content": message["content"]
        }
        for message in result
    ]
