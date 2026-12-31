from utils.database import get_connection
from psycopg import sql
from psycopg.types.json import Jsonb
from psycopg.rows import dict_row
from utils.validation import normalize_linkedin_url, validate_timezone

EDITABLE_FIELDS = ("linkedin_url", "target_role", "target_market", "timezone")


def update_user_profile(user_id, changes):
    """Change only the supplied fields. A new LinkedIn URL clears the scraped profile."""
    if not set(changes) <= set(EDITABLE_FIELDS):
        raise ValueError("Unknown profile field")
    changes = dict(changes)
    if "linkedin_url" in changes:
        url = changes["linkedin_url"]
        changes["linkedin_url"] = normalize_linkedin_url(url) if url else None
    if "timezone" in changes:
        changes["timezone"] = validate_timezone(changes["timezone"])

    assignments = [sql.SQL("{} = {}").format(sql.Identifier(name), sql.Placeholder(name)) for name in changes]
    if "linkedin_url" in changes:
        assignments += [sql.SQL(
            "{0} = CASE WHEN linkedin_url IS DISTINCT FROM %(linkedin_url)s THEN NULL ELSE {0} END"
        ).format(sql.Identifier(name)) for name in ("profile_data", "scraped_at")]
    assignments.append(sql.SQL("updated_at = CURRENT_TIMESTAMP"))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO user_profiles (user_id) VALUES (%s) ON CONFLICT DO NOTHING", (user_id,))
            cur.execute(sql.SQL("UPDATE user_profiles SET {} WHERE user_id = %(user_id)s").format(
                sql.SQL(", ").join(assignments)), {**changes, "user_id": user_id})


def save_user_profile(user_id, linkedin_url, target_role,
                      target_market, timezone="UTC"):
    update_user_profile(user_id, {"linkedin_url": linkedin_url, "target_role": target_role,
                                  "target_market": target_market, "timezone": timezone})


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
