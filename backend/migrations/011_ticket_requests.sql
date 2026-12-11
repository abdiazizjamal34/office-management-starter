-- Migration 011: Standalone Ticket Requests
-- Independent ticket requests without service catalog dependency
-- Applies only to office_management_dev

BEGIN;

-- =========================================================
-- 1. NEW PERMISSIONS
-- =========================================================

INSERT INTO permissions (code, description) VALUES
    ('ticket_requests.read', 'View ticket requests'),
    ('ticket_requests.manage', 'Create and manage ticket requests')
ON CONFLICT (code) DO NOTHING;

-- Grant to staff, department_manager, company_admin, finance_manager, accountant
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM roles r
CROSS JOIN permissions p
WHERE r.name IN ('staff', 'department_manager', 'company_admin', 'finance_manager', 'accountant')
  AND p.code IN ('ticket_requests.read', 'ticket_requests.manage')
ON CONFLICT DO NOTHING;


-- =========================================================
-- 2. TICKET REQUESTS TABLE
-- =========================================================

CREATE TABLE ticket_requests (
    id BIGSERIAL PRIMARY KEY,

    organization_id BIGINT NOT NULL
        REFERENCES organizations(id) ON DELETE CASCADE,

    tracking_id VARCHAR(12) NOT NULL UNIQUE
        CHECK (tracking_id ~ '^[0-9]{12}$'),

    customer_id BIGINT NOT NULL,
    customer_name_snapshot TEXT NOT NULL,
    customer_phone_snapshot TEXT NOT NULL,

    -- Route
    from_city TEXT NOT NULL,
    to_city TEXT NOT NULL,
    travel_date TIMESTAMPTZ,

    -- Pricing (all editable)
    buy_price NUMERIC(14,2) NOT NULL
        CHECK (buy_price >= 0),
    sell_price NUMERIC(14,2) NOT NULL
        CHECK (sell_price >= 0),

    currency CHAR(3) NOT NULL DEFAULT 'ETB'
        CHECK (currency = 'ETB'),

    -- Computed: commission = sell_price - buy_price
    commission NUMERIC(14,2) GENERATED ALWAYS AS (sell_price - buy_price) STORED,

    status TEXT NOT NULL DEFAULT 'quoted'
        CHECK (
            status IN (
                'quoted',
                'booked',
                'issued',
                'cancelled',
                'refunded',
                'rebooked'
            )
        ),

    notes TEXT NOT NULL DEFAULT '',
    airline_pnr TEXT,
    ticket_number TEXT,

    created_by BIGINT
        REFERENCES users(id) ON DELETE SET NULL,

    assigned_to BIGINT
        REFERENCES users(id) ON DELETE SET NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,

    UNIQUE (id, organization_id),

    CONSTRAINT fk_ticket_customer
        FOREIGN KEY (customer_id, organization_id)
        REFERENCES customers(id, organization_id)
        ON DELETE RESTRICT
);

CREATE INDEX idx_tickets_org_status
    ON ticket_requests(organization_id, status);

CREATE INDEX idx_tickets_customer
    ON ticket_requests(customer_id, created_at DESC);

CREATE INDEX idx_tickets_staff
    ON ticket_requests(assigned_to, status);

CREATE INDEX idx_tickets_route
    ON ticket_requests(from_city, to_city);

CREATE INDEX idx_tickets_travel_date
    ON ticket_requests(travel_date);


-- =========================================================
-- 3. TICKET STATUS HISTORY
-- =========================================================

CREATE TABLE ticket_status_history (
    id BIGSERIAL PRIMARY KEY,

    ticket_id BIGINT NOT NULL,
    organization_id BIGINT NOT NULL,

    previous_status TEXT,
    new_status TEXT NOT NULL
        CHECK (
            new_status IN (
                'quoted',
                'booked',
                'issued',
                'cancelled',
                'refunded',
                'rebooked'
            )
        ),

    changed_by BIGINT
        REFERENCES users(id) ON DELETE SET NULL,

    note TEXT NOT NULL DEFAULT '',

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_ticket_history_ticket
        FOREIGN KEY (ticket_id, organization_id)
        REFERENCES ticket_requests(id, organization_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_ticket_history_ticket
    ON ticket_status_history(ticket_id, created_at DESC);


-- =========================================================
-- 4. TICKET PAYMENTS
-- =========================================================

CREATE TABLE ticket_payments (
    id BIGSERIAL PRIMARY KEY,

    organization_id BIGINT NOT NULL
        REFERENCES organizations(id) ON DELETE CASCADE,

    ticket_id BIGINT NOT NULL,
    customer_id BIGINT NOT NULL,

    amount NUMERIC(14,2) NOT NULL
        CHECK (amount > 0),

    currency CHAR(3) NOT NULL DEFAULT 'ETB'
        CHECK (currency = 'ETB'),

    method TEXT NOT NULL DEFAULT 'cash'
        CHECK (method IN ('cash', 'card', 'bank_transfer', 'mobile_money', 'other')),

    reference TEXT,
    note TEXT NOT NULL DEFAULT '',

    received_by BIGINT
        REFERENCES users(id) ON DELETE SET NULL,

    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_ticket_payment_ticket
        FOREIGN KEY (ticket_id, organization_id)
        REFERENCES ticket_requests(id, organization_id)
        ON DELETE RESTRICT,

    CONSTRAINT fk_ticket_payment_customer
        FOREIGN KEY (customer_id, organization_id)
        REFERENCES customers(id, organization_id)
        ON DELETE RESTRICT
);

CREATE INDEX idx_ticket_payments_ticket
    ON ticket_payments(ticket_id, received_at DESC);

CREATE INDEX idx_ticket_payments_customer
    ON ticket_payments(customer_id, received_at DESC);

COMMIT;