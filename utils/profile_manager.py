from utils.database import get_connection
from psycopg.types.json import Jsonb


def save_user_profile(user_id, linkedin_url, target_role,
                      target_market, timezone="UTC"):

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO user_profiles
                (user_id, linkedin_url, target_role, 
                 target_market, timezone)

                VALUES (%s, %s, %s, %s, %s)

                ON CONFLICT (user_id)
                DO UPDATE SET
                    linkedin_url = EXCLUDED.linkedin_url,
                    target_role = EXCLUDED.target_role,
                    target_market = EXCLUDED.target_market,
                    timezone = EXCLUDED.timezone,
                    updated_at = CURRENT_TIMESTAMP;
            """, (user_id, linkedin_url, target_role,
                  target_market, timezone))

from psycopg.rows import dict_row
def get_user_profile(user_id):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT * from user_profiles
                WHERE user_id= %s;
                """,(user_id,))
            result= cur.fetchone()
    return result

def save_scraped_profile(user_id, profile_data):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE user_profiles
                SET profile_data = %s,
                    scraped_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE user_id = %s;
            """, (Jsonb(profile_data), user_id))

            return cur.rowcount > 0
