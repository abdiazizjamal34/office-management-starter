-- Migration 006: Service Categories & Pricing
-- Adds service_category enum, base_price, buy_price, sell_price to services table
-- Applies only to office_management_dev

BEGIN;

CREATE TYPE service_category AS ENUM ('visa', 'ticketing', 'facilitation');

ALTER TABLE services ADD COLUMN category service_category NOT NULL DEFAULT 'facilitation';

-- Rename existing price column to base_price for clarity
ALTER TABLE services RENAME COLUMN price TO base_price;

-- Ticketing-specific prices (nullable, only used when category = 'ticketing')
ALTER TABLE services ADD COLUMN buy_price NUMERIC(14,2)
    CHECK (buy_price IS NULL OR buy_price >= 0);

ALTER TABLE services ADD COLUMN sell_price NUMERIC(14,2)
    CHECK (sell_price IS NULL OR sell_price >= 0);

-- Ensure sell_price >= buy_price when both are set
ALTER TABLE services ADD CONSTRAINT chk_services_ticketing_prices
    CHECK (
        category != 'ticketing'
        OR (buy_price IS NOT NULL AND sell_price IS NOT NULL AND sell_price >= buy_price)
    );

-- Index for filtering by category
CREATE INDEX idx_services_org_category
    ON services(organization_id, category);

COMMIT;