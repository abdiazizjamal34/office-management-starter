
-- Secure Telegram account linking.
-- Applies only to the new Office Management Platform database.

BEGIN;

CREATE TABLE telegram_link_codes (
    id BIGSERIAL PRIMARY KEY,

    user_id BIGINT NOT NULL
        REFERENCES users(id) ON DELETE CASCADE,

    code_hash CHAR(64) NOT NULL UNIQUE,

    expires_at TIMESTAMPTZ NOT NULL,

    used_at TIMESTAMPTZ,

    revoked_at TIMESTAMPTZ,

    attempt_count INTEGER NOT NULL DEFAULT 0
        CHECK (attempt_count BETWEEN 0 AND 5),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT chk_telegram_link_code_expiry
        CHECK (expires_at > created_at),

    CONSTRAINT chk_telegram_link_code_state
        CHECK (NOT (used_at IS NOT NULL AND revoked_at IS NOT NULL))
);

CREATE INDEX idx_telegram_link_codes_user
    ON telegram_link_codes(user_id, created_at DESC);

CREATE INDEX idx_telegram_link_codes_expiry
    ON telegram_link_codes(expires_at);

CREATE INDEX idx_telegram_link_codes_active
    ON telegram_link_codes(user_id)
    WHERE used_at IS NULL AND revoked_at IS NULL;

COMMIT;
