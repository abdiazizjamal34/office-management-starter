-- Fresh-install migration for a NEW, EMPTY Office Management Platform database.
-- This does not connect to or modify the existing Telegram bot database.

BEGIN;

CREATE TABLE organizations (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    base_currency CHAR(3) NOT NULL DEFAULT 'ETB' CHECK (base_currency = 'ETB'),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO organizations (name, slug, base_currency)
VALUES (:'company_name', :'company_slug', 'ETB');

CREATE TABLE users (
    id BIGSERIAL PRIMARY KEY,
    telegram_id BIGINT UNIQUE,
    full_name TEXT NOT NULL,
    email TEXT UNIQUE,
    password_hash TEXT,
    -- Kept for compatibility with the legacy bot's role vocabulary if it is
    -- integrated later. The new API authorizes via user_roles, not this field.
    role TEXT NOT NULL DEFAULT 'staff' CHECK (role IN ('admin', 'staff', 'customer')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    organization_id BIGINT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_users_email_lower UNIQUE (email)
);
CREATE UNIQUE INDEX uq_users_email_lower_idx ON users (LOWER(email)) WHERE email IS NOT NULL;

CREATE TABLE roles (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE permissions (
    id BIGSERIAL PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE role_permissions (
    role_id BIGINT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    permission_id BIGINT NOT NULL REFERENCES permissions(id) ON DELETE CASCADE,
    PRIMARY KEY (role_id, permission_id)
);

CREATE TABLE user_roles (
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role_id BIGINT NOT NULL REFERENCES roles(id) ON DELETE RESTRICT,
    organization_id BIGINT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, role_id, organization_id)
);

INSERT INTO roles (name, description) VALUES
 ('company_admin', 'Company-wide administration'),
 ('department_manager', 'Manage an assigned department'),
 ('hr_manager', 'Manage employees and HR records'),
 ('finance_manager', 'Manage income, expenses and financial reports'),
 ('accountant', 'Record and review financial transactions'),
 ('staff', 'Standard employee access'),
 ('customer', 'Customer self-service access');

INSERT INTO permissions (code, description) VALUES
 ('users.read', 'View users'), ('users.manage', 'Create and manage users'),
 ('departments.read', 'View departments'), ('departments.manage', 'Manage departments'),
 ('employees.read', 'View employees'), ('employees.manage', 'Create and manage employees'),
 ('services.read', 'View services'), ('services.manage', 'Manage services'),
 ('requests.read', 'View authorized service requests'), ('requests.manage', 'Manage service requests'),
 ('finance.read', 'View financial records'), ('finance.manage', 'Record income and expenses'),
 ('reports.read', 'View reports'), ('audit.read', 'View audit events');

INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM roles r CROSS JOIN permissions p
WHERE r.name = 'company_admin';

CREATE TABLE departments (
    id BIGSERIAL PRIMARY KEY,
    organization_id BIGINT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    manager_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (organization_id, name)
);

CREATE TABLE employees (
    id BIGSERIAL PRIMARY KEY,
    organization_id BIGINT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id BIGINT UNIQUE REFERENCES users(id) ON DELETE SET NULL,
    department_id BIGINT REFERENCES departments(id) ON DELETE SET NULL,
    employee_number TEXT NOT NULL,
    job_title TEXT NOT NULL DEFAULT '',
    phone TEXT,
    hire_date DATE,
    employment_status TEXT NOT NULL DEFAULT 'active'
        CHECK (employment_status IN ('active', 'inactive', 'on_leave', 'terminated')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (organization_id, employee_number)
);

CREATE TABLE audit_logs (
    id BIGSERIAL PRIMARY KEY,
    organization_id BIGINT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    actor_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Basic cash-basis income/expense tracking in ETB; not double-entry accounting.
CREATE TABLE income_entries (
    id BIGSERIAL PRIMARY KEY,
    organization_id BIGINT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    amount NUMERIC(14,2) NOT NULL CHECK (amount > 0),
    currency CHAR(3) NOT NULL DEFAULT 'ETB' CHECK (currency = 'ETB'),
    category TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    recorded_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE expense_entries (
    id BIGSERIAL PRIMARY KEY,
    organization_id BIGINT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    amount NUMERIC(14,2) NOT NULL CHECK (amount > 0),
    currency CHAR(3) NOT NULL DEFAULT 'ETB' CHECK (currency = 'ETB'),
    category TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    paid_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    recorded_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_users_org ON users(organization_id);
CREATE INDEX idx_employees_org_department ON employees(organization_id, department_id);
CREATE INDEX idx_audit_org_created ON audit_logs(organization_id, created_at DESC);
CREATE INDEX idx_income_org_date ON income_entries(organization_id, received_at DESC);
CREATE INDEX idx_expenses_org_date ON expense_entries(organization_id, paid_at DESC);

COMMIT;
