-- Migration 008: Service Request Payments
-- Creates service_request_payments table for tracking deposits, full payments, partials, refunds
-- Applies only to office_management_dev

BEGIN;

CREATE TABLE service_request_payments (
    id BIGSERIAL PRIMARY KEY,

    request_id BIGINT NOT NULL
        REFERENCES service_requests(id) ON DELETE CASCADE,

    organization_id BIGINT NOT NULL
        REFERENCES organizations(id) ON DELETE CASCADE,

    amount NUMERIC(14,2) NOT NULL
        CHECK (amount > 0),

    currency CHAR(3) NOT NULL DEFAULT 'ETB'
        CHECK (currency = 'ETB'),

    payment_type TEXT NOT NULL
        CHECK (payment_type IN ('deposit', 'full', 'partial', 'refund')),

    payment_method TEXT NOT NULL DEFAULT 'cash'
        CHECK (payment_method IN ('cash', 'bank_transfer', 'card', 'mobile_money', 'other')),

    reference TEXT, -- invoice number, transaction ID, bank ref, etc.

    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    recorded_by BIGINT
        REFERENCES users(id) ON DELETE SET NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Index for request payment history
CREATE INDEX idx_payments_request
    ON service_request_payments(request_id, received_at DESC);

-- Index for org-wide payment reports
CREATE INDEX idx_payments_org_date
    ON service_request_payments(organization_id, received_at DESC);

-- Index for payment type filtering
CREATE INDEX idx_payments_type
    ON service_request_payments(payment_type, received_at DESC);

COMMIT;