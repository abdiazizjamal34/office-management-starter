
-- Migration 003: Service Management
-- Adds service catalog, requirements, customers and service requests.
-- Applies only to office_management_dev.

BEGIN;

-- =========================================================
-- 1. ADD CUSTOMER PERMISSIONS
-- =========================================================

INSERT INTO permissions (code, description) VALUES
    ('customers.read', 'View authorized customer records'),
    ('customers.manage', 'Create and manage customer records')
ON CONFLICT (code) DO NOTHING;

-- Ensure company_admin receives all existing and new permissions.
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM roles r
CROSS JOIN permissions p
WHERE r.name = 'company_admin'
ON CONFLICT DO NOTHING;

-- Staff can browse services, register customers and manage requests.
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM roles r
JOIN permissions p ON p.code IN (
    'services.read',
    'requests.read',
    'requests.manage',
    'customers.read',
    'customers.manage'
)
WHERE r.name = 'staff'
ON CONFLICT DO NOTHING;

-- Department managers can oversee service requests.
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM roles r
JOIN permissions p ON p.code IN (
    'services.read',
    'requests.read',
    'requests.manage',
    'customers.read'
)
WHERE r.name = 'department_manager'
ON CONFLICT DO NOTHING;


-- =========================================================
-- 2. SERVICES
-- =========================================================

CREATE TABLE services (
    id BIGSERIAL PRIMARY KEY,

    organization_id BIGINT NOT NULL
        REFERENCES organizations(id) ON DELETE CASCADE,

    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',

    price NUMERIC(14,2) NOT NULL DEFAULT 0
        CHECK (price >= 0),

    currency CHAR(3) NOT NULL DEFAULT 'ETB'
        CHECK (currency = 'ETB'),

    estimated_days INTEGER
        CHECK (estimated_days IS NULL OR estimated_days >= 0),

    is_active BOOLEAN NOT NULL DEFAULT TRUE,

    created_by BIGINT
        REFERENCES users(id) ON DELETE SET NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (id, organization_id),
    UNIQUE (organization_id, name)
);

CREATE INDEX idx_services_org_active
    ON services(organization_id, is_active);


-- =========================================================
-- 3. SERVICE REQUIREMENTS
-- =========================================================

CREATE TABLE service_requirements (
    id BIGSERIAL PRIMARY KEY,

    service_id BIGINT NOT NULL,
    organization_id BIGINT NOT NULL,

    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',

    is_required BOOLEAN NOT NULL DEFAULT TRUE,
    sort_order INTEGER NOT NULL DEFAULT 0,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_requirement_service
        FOREIGN KEY (service_id, organization_id)
        REFERENCES services(id, organization_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_service_requirements_service
    ON service_requirements(service_id, sort_order);


-- =========================================================
-- 4. CUSTOMERS
-- =========================================================

CREATE TABLE customers (
    id BIGSERIAL PRIMARY KEY,

    organization_id BIGINT NOT NULL
        REFERENCES organizations(id) ON DELETE CASCADE,

    full_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    email TEXT,

    phone_verified_at TIMESTAMPTZ,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (id, organization_id)
);

CREATE INDEX idx_customers_org_phone
    ON customers(organization_id, phone);

CREATE INDEX idx_customers_org_name
    ON customers(organization_id, full_name);


-- =========================================================
-- 5. SERVICE REQUESTS
-- =========================================================

CREATE TABLE service_requests (
    id BIGSERIAL PRIMARY KEY,

    organization_id BIGINT NOT NULL
        REFERENCES organizations(id) ON DELETE CASCADE,

    tracking_id VARCHAR(12) NOT NULL UNIQUE
        CHECK (tracking_id ~ '^[0-9]{12}$'),

    customer_id BIGINT NOT NULL,
    service_id BIGINT NOT NULL,

    -- Preserve historical customer and service information.
    customer_name_snapshot TEXT NOT NULL,
    customer_phone_snapshot TEXT NOT NULL,
    service_name_snapshot TEXT NOT NULL,

    -- Preserve the price agreed when the request was created.
    price_snapshot NUMERIC(14,2) NOT NULL
        CHECK (price_snapshot >= 0),

    currency CHAR(3) NOT NULL DEFAULT 'ETB'
        CHECK (currency = 'ETB'),

    status TEXT NOT NULL DEFAULT 'registered'
        CHECK (
            status IN (
                'registered',
                'in_progress',
                'ready',
                'completed',
                'cancelled'
            )
        ),

    notes TEXT NOT NULL DEFAULT '',

    created_by BIGINT
        REFERENCES users(id) ON DELETE SET NULL,

    assigned_to BIGINT
        REFERENCES users(id) ON DELETE SET NULL,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,

    UNIQUE (id, organization_id),

    CONSTRAINT fk_request_customer
        FOREIGN KEY (customer_id, organization_id)
        REFERENCES customers(id, organization_id)
        ON DELETE RESTRICT,

    CONSTRAINT fk_request_service
        FOREIGN KEY (service_id, organization_id)
        REFERENCES services(id, organization_id)
        ON DELETE RESTRICT
);

CREATE INDEX idx_requests_org_status
    ON service_requests(organization_id, status);

CREATE INDEX idx_requests_customer
    ON service_requests(customer_id, created_at DESC);

CREATE INDEX idx_requests_staff
    ON service_requests(assigned_to, status);

CREATE INDEX idx_requests_created
    ON service_requests(organization_id, created_at DESC);


-- =========================================================
-- 6. REQUEST STATUS HISTORY
-- =========================================================

CREATE TABLE request_status_history (
    id BIGSERIAL PRIMARY KEY,

    request_id BIGINT NOT NULL,
    organization_id BIGINT NOT NULL,

    previous_status TEXT,

    new_status TEXT NOT NULL
        CHECK (
            new_status IN (
                'registered',
                'in_progress',
                'ready',
                'completed',
                'cancelled'
            )
        ),

    changed_by BIGINT
        REFERENCES users(id) ON DELETE SET NULL,

    note TEXT NOT NULL DEFAULT '',

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT fk_history_request
        FOREIGN KEY (request_id, organization_id)
        REFERENCES service_requests(id, organization_id)
        ON DELETE CASCADE
);

CREATE INDEX idx_request_history_request
    ON request_status_history(request_id, created_at DESC);


COMMIT;
