-- Migration 010: Permissions for Travel Agency Features
-- Adds permissions for service categories, ticketing, payments, and finance-request linking
-- Applies only to office_management_dev

BEGIN;

INSERT INTO permissions (code, description) VALUES
    ('services.manage_categories', 'Manage service categories and category-specific pricing'),
    ('requests.manage_ticketing', 'Record ticket buy/sell prices, ticket numbers, and invoice references'),
    ('requests.manage_payments', 'Record and view payments linked to service requests'),
    ('finance.view_request_link', 'View finance entries linked to service requests')
ON CONFLICT (code) DO NOTHING;

-- company_admin gets all permissions (existing + new)
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM roles r
CROSS JOIN permissions p
WHERE r.name = 'company_admin'
ON CONFLICT DO NOTHING;

-- staff: can manage ticketing details and record payments on their requests
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM roles r
JOIN permissions p ON p.code IN (
    'requests.manage_ticketing',
    'requests.manage_payments'
)
WHERE r.name = 'staff'
ON CONFLICT DO NOTHING;

-- department_manager: can oversee ticketing and payments in their department
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM roles r
JOIN permissions p ON p.code IN (
    'requests.manage_ticketing',
    'requests.manage_payments',
    'finance.view_request_link'
)
WHERE r.name = 'department_manager'
ON CONFLICT DO NOTHING;

-- finance_manager: can view finance-request links and manage payments
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM roles r
JOIN permissions p ON p.code IN (
    'requests.manage_payments',
    'finance.view_request_link'
)
WHERE r.name = 'finance_manager'
ON CONFLICT DO NOTHING;

-- accountant: can view finance-request links
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id
FROM roles r
JOIN permissions p ON p.code = 'finance.view_request_link'
WHERE r.name = 'accountant'
ON CONFLICT DO NOTHING;

-- hr_manager: no new permissions for this feature set

COMMIT;