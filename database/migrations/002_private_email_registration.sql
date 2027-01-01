-- Apply after 001. Back up first. This changes constraints and indexes, not rows.
-- Registration must not reveal whether an email is in use, so several unverified
-- accounts may share one, but only one account per email can be verified.
-- If two verified accounts already share an email, it fails and changes nothing.
BEGIN;
DO $$
DECLARE item record;
BEGIN
    FOR item IN
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'users'::regclass AND contype = 'u'
        AND conkey = ARRAY[(SELECT attnum FROM pg_attribute
                            WHERE attrelid = 'users'::regclass AND attname = 'email')]
    LOOP
        EXECUTE format('ALTER TABLE users DROP CONSTRAINT %I', item.conname);
    END LOOP;
END $$;
DROP INDEX IF EXISTS idx_users_email_lower;
CREATE INDEX IF NOT EXISTS idx_users_email ON users (lower(email));
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_verified_email ON users (lower(email)) WHERE email_verified;
COMMIT;
