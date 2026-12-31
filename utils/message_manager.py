from utils.database import get_connection
from psycopg.rows import dict_row


def get_conversation_history(user_id, conversation_id, include_timestamps=False, limit=None):
    """With a limit, return the first exchange plus the latest messages."""
    query = """
        SELECT messages.message_id,
               messages.role,
               messages.content,
               messages.created_at
        FROM messages
        JOIN conversations
        ON messages.conversation_id =
           conversations.conversation_id
        WHERE conversations.user_id = %s
        AND conversations.conversation_id = %s
    """
    key = (user_id, conversation_id)

    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            if limit is None:
                result = cur.execute(query + " ORDER BY messages.message_id ASC", key).fetchall()
            else:
                latest = cur.execute(query + " ORDER BY messages.message_id DESC LIMIT %s", (*key, limit)).fetchall()
                first = cur.execute(query + " ORDER BY messages.message_id ASC LIMIT 2", key).fetchall()
                unique = {message["message_id"]: message for message in first + latest}
                result = [unique[message_id] for message_id in sorted(unique)]

    if include_timestamps:
        return result

    return [
        {
            "role": message["role"],
            "content": message["content"]
        }
        for message in result
    ]
