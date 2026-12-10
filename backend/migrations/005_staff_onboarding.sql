BEGIN;

ALTER TABLE users
    ADD COLUMN telegram_username TEXT;

CREATE TABLE staff_invitations (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    organization_id BIGINT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    token_hash CHAR(64) NOT NULL UNIQUE,
    expected_telegram_username TEXT,
    expires_at TIMESTAMPTZ NOT NULL,
    claimed_telegram_id BIGINT,
    claimed_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    created_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_staff_invitation_expiry CHECK (expires_at > created_at),
    CONSTRAINT chk_staff_invitation_state CHECK (
        NOT (completed_at IS NOT NULL AND revoked_at IS NOT NULL)
    )
);

CREATE INDEX idx_staff_invitations_user_created
    ON staff_invitations(user_id, created_at DESC);

CREATE INDEX idx_staff_invitations_active
    ON staff_invitations(organization_id, expires_at)
    WHERE completed_at IS NULL AND revoked_at IS NULL;

COMMIT;
