-- Migration 009: Finance Link to Service Requests
-- Adds request_id to income_entries for traceability
-- Applies only to office_management_dev

BEGIN;

ALTER TABLE income_entries ADD COLUMN request_id BIGINT
    REFERENCES service_requests(id) ON DELETE SET NULL;

CREATE INDEX idx_income_request
    ON income_entries(request_id)
    WHERE request_id IS NOT NULL;

-- Also add to expense_entries for symmetry (e.g., ticket refunds, visa fees paid to embassy)
ALTER TABLE expense_entries ADD COLUMN request_id BIGINT
    REFERENCES service_requests(id) ON DELETE SET NULL;

CREATE INDEX idx_expense_request
    ON expense_entries(request_id)
    WHERE request_id IS NOT NULL;

COMMIT;