-- For databases created before this change. New databases get this from schema.sql.
-- Back up first. This adds two indexes and changes no rows. If existing accounts
-- differ only by letter case it fails and changes nothing. Find those accounts with:
--   SELECT lower(username), array_agg(user_id) FROM users GROUP BY 1 HAVING count(*) > 1;
--   SELECT lower(email), array_agg(user_id) FROM users GROUP BY 1 HAVING count(*) > 1;
BEGIN;
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_lower ON users (lower(username));
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower ON users (lower(email));
COMMIT;
