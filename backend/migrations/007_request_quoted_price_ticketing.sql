-- Migration 007: Service Request Quoted Price + Ticketing Fields
-- Adds quoted_price and ticketing-specific fields to service_requests
-- Applies only to office_management_dev

BEGIN;

-- Quoted price at request creation (may differ from service base_price)
ALTER TABLE service_requests ADD COLUMN quoted_price NUMERIC(14,2) NOT NULL DEFAULT 0
    CHECK (quoted_price >= 0);

-- Ticketing-specific fields (nullable, only for category='ticketing')
ALTER TABLE service_requests ADD COLUMN from_city TEXT;
ALTER TABLE service_requests ADD COLUMN to_city TEXT;
ALTER TABLE service_requests ADD COLUMN ticket_number TEXT;
ALTER TABLE service_requests ADD COLUMN invoice_ref TEXT;
ALTER TABLE service_requests ADD COLUMN buy_price NUMERIC(14,2)
    CHECK (buy_price IS NULL OR buy_price >= 0);
ALTER TABLE service_requests ADD COLUMN sell_price NUMERIC(14,2)
    CHECK (sell_price IS NULL OR sell_price >= 0);

-- Ensure sell_price >= buy_price when both are set on request
ALTER TABLE service_requests ADD CONSTRAINT chk_requests_ticketing_prices
    CHECK (
        buy_price IS NULL OR sell_price IS NULL OR sell_price >= buy_price
    );

-- Index for ticketing lookups by ticket number
CREATE INDEX idx_requests_ticket_number
    ON service_requests(ticket_number)
    WHERE ticket_number IS NOT NULL;

-- Index for ticketing route queries
CREATE INDEX idx_requests_route
    ON service_requests(from_city, to_city)
    WHERE from_city IS NOT NULL AND to_city IS NOT NULL;

-- Backfill: quoted_price = price_snapshot for existing requests
UPDATE service_requests SET quoted_price = price_snapshot WHERE quoted_price = 0;

COMMIT;