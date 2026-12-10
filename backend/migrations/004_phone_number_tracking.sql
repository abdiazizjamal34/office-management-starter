
BEGIN;

-- Ensure one customer per normalized phone number per organization.
-- This index may already exist from our earlier manual SQL command.
CREATE UNIQUE INDEX IF NOT EXISTS uq_customers_org_phone
ON customers (organization_id, phone);

-- Remove the old unique tracking ID restriction.
ALTER TABLE service_requests
DROP CONSTRAINT IF EXISTS service_requests_tracking_id_key;

-- Remove the old 12-digit tracking ID restriction.
ALTER TABLE service_requests
DROP CONSTRAINT IF EXISTS service_requests_tracking_id_check;

-- Allow international phone numbers such as +251912345678.
ALTER TABLE service_requests
ALTER COLUMN tracking_id TYPE TEXT
USING tracking_id::TEXT;

-- Tracking phone number is now a searchable, non-unique value.
CREATE INDEX IF NOT EXISTS idx_requests_tracking_phone
ON service_requests (organization_id, tracking_id);

COMMIT;
