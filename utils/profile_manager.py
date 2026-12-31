from utils.database import get_connection
from psycopg.types.json import Jsonb
from psycopg.rows import dict_row
from utils.validation import normalize_linkedin_url, validate_timezone


def save_user_profile(user_id, linkedin_url, target_role,
                      target_market, timezone="UTC"):

    linkedin_url = normalize_linkedin_url(linkedin_url) if linkedin_url else None
    timezone = validate_timezone(timezone)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO user_profiles
                (user_id, linkedin_url, target_role, 
                 target_market, timezone)

                VALUES (%s, %s, %s, %s, %s)

                ON CONFLICT (user_id)
                DO UPDATE SET
                    profile_data = CASE
                        WHEN user_profiles.linkedin_url IS DISTINCT FROM EXCLUDED.linkedin_url
                        THEN NULL ELSE user_profiles.profile_data END,
                    scraped_at = CASE
                        WHEN user_profiles.linkedin_url IS DISTINCT FROM EXCLUDED.linkedin_url
                        THEN NULL ELSE user_profiles.scraped_at END,
                    linkedin_url = EXCLUDED.linkedin_url,
                    target_role = EXCLUDED.target_role,
                    target_market = EXCLUDED.target_market,
                    timezone = EXCLUDED.timezone,
                    updated_at = CURRENT_TIMESTAMP;
            """, (user_id, linkedin_url, target_role,
                  target_market, timezone))

def get_user_profile(user_id):
    with get_connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT * from user_profiles
                WHERE user_id= %s;
                """,(user_id,))
            result= cur.fetchone()
    return result

def save_scraped_profile(user_id, profile_data, expected_url):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE user_profiles
                SET profile_data = %s,
                    scraped_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE user_id = %s AND linkedin_url = %s;
            """, (Jsonb(profile_data), user_id, expected_url))

            return cur.rowcount > 0

