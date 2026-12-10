# Travel Agency Service & Finance System — Spec

**Branch:** `feat/travel-agency-services-finance`  
**Status:** Draft v1.0 — Ready for implementation  
**Scope:** Core service catalog, dynamic pricing, ticketing workflow, finance integration, Telegram bot flows  

---

## 1. Problem Statement (ELI10)

We run a travel agency in Ethiopia. Our staff uses a Telegram bot to manage customer requests. Current system has basic services with a single price. We need:

- **Service categories**: Visa, Ticketing, Facilitation — each behaves differently
- **Dynamic pricing**: Visa has base price (2,000 ETB) but staff quotes 3,200 ETB (includes commission). Ticketing has **buy price** (what airline charges us) and **sell price** (what customer pays). Commission = sell - buy (auto-calculated).
- **Service requirements**: Staff must see checklist per service (e.g., "Passport copy", "Photo", "Bank statement" for Indian visa)
- **Service requests with custom prices**: When creating a request, staff enters the actual quoted price (may differ from catalog)
- **Payment tracking**: Link deposits/full payments to service requests so finance sees what's paid
- **Ticketing workflow**: From/To, ticket number, invoice ref, buy/sell/commission all recorded to finance when sold
- **Progress visibility**: Any staff picking up a request sees full history — requirements, quotes, payments, notes

All via Telegram bot (v1).

---

## 2. Current State (Verified)

| Component | Status | Key Files |
|-----------|--------|-----------|
| Service catalog | ✅ Basic | `service_routes.py`, `schemas.py:120-164`, migration `003` |
| Service requirements | ✅ Exists | `service_requirements` table, CRUD endpoints |
| Service requests | ✅ Basic lifecycle | `request_routes.py`, `schemas.py:186-200` |
| Customers | ✅ Phone-deduped | `customer_routes.py`, `customers` table |
| Finance (income/expense) | ✅ Basic ETB | `main.py:165-192`, `income_entries`, `expense_entries` |
| Telegram bot | ✅ Full menu | `handlers.py`, `api_client.py`, `bot.py` |
| Staff onboarding | ✅ Mini App | `telegram_routes.py:1569-1655`, `staff_setup.html` |
| Audit logging | ✅ All mutations | `audit_logs` table, every write endpoint |

**Gaps for travel agency:**
- No service categories (visa/ticketing/facilitation)
- Single `price` field — no buy/sell/commission
- Service request creation doesn't accept custom quoted price
- No payment linkage to service requests
- No ticketing-specific fields (from/to, ticket_number, invoice_ref)
- Finance entries not connected to service requests

---

## 3. Scope — In / Out

### ✅ In Scope (MVP)
1. Service categories enum + category-specific fields
2. Service catalog: base_price + category fields (buy_price/sell_price for ticketing)
3. Service requirements (already exists — enhance usage)
4. Service request creation with **quoted_price** override
5. Payment linkage: `service_request_payments` table + endpoints
6. Ticketing workflow: from_city, to_city, ticket_number, invoice_ref, buy_price, sell_price
7. Finance integration: auto-create income_entry when ticket sold / visa paid
8. Telegram bot flows for all above
9. Progress view: unified timeline per request (requirements, quotes, payments, status changes, notes)

### ❌ Out of Scope (Defer)
- Multi-currency (ETB only per current constraint)
- Refund/void workflows
- Commission splits between agents
- Airline/GDS integration (manual entry v1)
- Web dashboard (Telegram-only v1)
- Customer-facing portal
- Reporting/analytics endpoints

---

## 4. Data Model Changes

### 4.1 New Enum: `service_category`
```sql
CREATE TYPE service_category AS ENUM ('visa', 'ticketing', 'facilitation');
```

### 4.2 Modified `services` Table
```sql
ALTER TABLE services ADD COLUMN category service_category NOT NULL DEFAULT 'facilitation';
ALTER TABLE services ADD COLUMN base_price NUMERIC(14,2) NOT NULL DEFAULT 0 CHECK (base_price >= 0);
-- Keep existing `price` as deprecated alias or rename to `base_price` via migration
-- For ticketing:
ALTER TABLE services ADD COLUMN buy_price NUMERIC(14,2) CHECK (buy_price IS NULL OR buy_price >= 0);
ALTER TABLE services ADD COLUMN sell_price NUMERIC(14,2) CHECK (sell_price IS NULL OR sell_price >= 0);
-- commission = sell_price - buy_price (computed, not stored)
```

### 4.3 Modified `service_requests` Table
```sql
-- Quoted price at request creation (may differ from service base_price)
ALTER TABLE service_requests ADD COLUMN quoted_price NUMERIC(14,2) NOT NULL DEFAULT 0 CHECK (quoted_price >= 0);

-- Ticketing-specific fields (nullable, only for category='ticketing')
ALTER TABLE service_requests ADD COLUMN from_city TEXT;
ALTER TABLE service_requests ADD COLUMN to_city TEXT;
ALTER TABLE service_requests ADD COLUMN ticket_number TEXT;
ALTER TABLE service_requests ADD COLUMN invoice_ref TEXT;
ALTER TABLE service_requests ADD COLUMN buy_price NUMERIC(14,2) CHECK (buy_price IS NULL OR buy_price >= 0);
ALTER TABLE service_requests ADD COLUMN sell_price NUMERIC(14,2) CHECK (sell_price IS NULL OR sell_price >= 0);

-- Index for ticketing lookups
CREATE INDEX idx_requests_ticket_number ON service_requests(ticket_number) WHERE ticket_number IS NOT NULL;
```

### 4.4 New Table: `service_request_payments`
```sql
CREATE TABLE service_request_payments (
    id BIGSERIAL PRIMARY KEY,
    request_id BIGINT NOT NULL REFERENCES service_requests(id) ON DELETE CASCADE,
    organization_id BIGINT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    amount NUMERIC(14,2) NOT NULL CHECK (amount > 0),
    currency CHAR(3) NOT NULL DEFAULT 'ETB' CHECK (currency = 'ETB'),
    payment_type TEXT NOT NULL CHECK (payment_type IN ('deposit', 'full', 'partial', 'refund')),
    payment_method TEXT NOT NULL DEFAULT 'cash' CHECK (payment_method IN ('cash', 'bank_transfer', 'card', 'mobile_money', 'other')),
    reference TEXT, -- invoice number, transaction ID, etc.
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    recorded_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (request_id, id) -- for composite FK if needed
);

CREATE INDEX idx_payments_request ON service_request_payments(request_id, received_at DESC);
CREATE INDEX idx_payments_org_date ON service_request_payments(organization_id, received_at DESC);
```

### 4.5 Modified `income_entries` — Link to Service Request
```sql
ALTER TABLE income_entries ADD COLUMN request_id BIGINT REFERENCES service_requests(id) ON DELETE SET NULL;
CREATE INDEX idx_income_request ON income_entries(request_id) WHERE request_id IS NOT NULL;
```

### 4.6 Service Requirements — Already Exists, Ensure Usage
No schema change. Ensure bot shows requirements when staff views service or creates request.

---

## 5. API Changes

### 5.1 Services — Enhanced Schemas & Endpoints

**New Schemas** (`schemas.py`):
```python
class ServiceCategory(str, Enum):
    visa = "visa"
    ticketing = "ticketing"
    facilitation = "facilitation"

class ServiceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str = Field(default="", max_length=3000)
    category: ServiceCategory = ServiceCategory.facilitation
    base_price: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    # Ticketing-specific (required if category=ticketing)
    buy_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    sell_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    estimated_days: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_ticketing_prices(self):
        if self.category == ServiceCategory.ticketing:
            if self.buy_price is None or self.sell_price is None:
                raise ValueError("Ticketing services require buy_price and sell_price")
            if self.sell_price < self.buy_price:
                raise ValueError("sell_price must be >= buy_price")
        return self

class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=3000)
    category: ServiceCategory | None = None
    base_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    buy_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    sell_price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    estimated_days: int | None = Field(default=None, ge=0)
    is_active: bool | None = None

class ServiceOutput(BaseModel):
    id: int
    name: str
    description: str
    category: ServiceCategory
    base_price: Decimal
    currency: str = "ETB"
    buy_price: Decimal | None
    sell_price: Decimal | None
    commission: Decimal | None  # computed: sell_price - buy_price
    estimated_days: int | None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    requirements: list[ServiceRequirementOutput] = Field(default_factory=list)
```

**Endpoints** (`service_routes.py`):
- `POST /api/services` — create with category + prices
- `PATCH /api/services/{id}` — update (category change allowed only if no requests exist)
- `GET /api/services` — list with category filter
- `GET /api/services/{id}` — detail with requirements + computed commission

### 5.2 Service Requests — Quoted Price + Ticketing Fields

**New Schemas** (`schemas.py`):
```python
class ServiceRequestCreate(BaseModel):
    customer_id: int
    service_id: int
    assigned_to: int | None = None
    notes: str = Field(default="", max_length=3000)
    # Quoted price at creation (overrides service base_price)
    quoted_price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    # Ticketing-specific (required if service.category == ticketing)
    from_city: str | None = Field(default=None, max_length=100)
    to_city: str | None = Field(default=None, max_length=100)

class ServiceRequestTicketingUpdate(BaseModel):
    # Called when ticket is secured
    ticket_number: str = Field(min_length=1, max_length=50)
    buy_price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    sell_price: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    invoice_ref: str | None = Field(default=None, max_length=100)

class ServiceRequestOutput(BaseModel):
    id: int
    tracking_id: str  # customer phone
    customer_id: int
    customer_name_snapshot: str
    customer_phone_snapshot: str
    service_id: int
    service_name_snapshot: str
    service_category: ServiceCategory
    quoted_price: Decimal
    price_snapshot: Decimal  # legacy, equals quoted_price at creation
    currency: str
    status: str
    notes: str
    # Ticketing fields
    from_city: str | None
    to_city: str | None
    ticket_number: str | None
    invoice_ref: str | None
    buy_price: Decimal | None
    sell_price: Decimal | None
    commission: Decimal | None  # computed
    # Progress
    assigned_to: int | None
    assignee_name: str | None
    created_by: int
    creator_name: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    # Aggregated
    total_paid: Decimal
    balance_due: Decimal
    requirements: list[ServiceRequirementOutput] = Field(default_factory=list)
```

**Endpoints** (`request_routes.py`):
- `POST /api/service-requests` — create with `quoted_price` + ticketing fields
- `PATCH /api/service-requests/{id}/ticketing` — update ticketing details (buy/sell/ticket_number/invoice_ref)
- `GET /api/service-requests/{id}` — detail with requirements, payments, status history
- `GET /api/service-requests/{id}/progress` — unified timeline (requirements, quotes, payments, status, notes)

### 5.3 Payments — New Endpoints

**Schemas** (`schemas.py`):
```python
class PaymentType(str, Enum):
    deposit = "deposit"
    full = "full"
    partial = "partial"
    refund = "refund"

class PaymentMethod(str, Enum):
    cash = "cash"
    bank_transfer = "bank_transfer"
    card = "card"
    mobile_money = "mobile_money"
    other = "other"

class ServiceRequestPaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    payment_type: PaymentType
    payment_method: PaymentMethod = PaymentMethod.cash
    reference: str | None = Field(default=None, max_length=100)
    received_at: datetime | None = None  # defaults to now

class ServiceRequestPaymentOutput(BaseModel):
    id: int
    request_id: int
    amount: Decimal
    currency: str
    payment_type: PaymentType
    payment_method: PaymentMethod
    reference: str | None
    received_at: datetime
    recorded_by: int | None
    recorder_name: str | None
    created_at: datetime
```

**Endpoints** (`request_routes.py` or new `payment_routes.py`):
- `POST /api/service-requests/{request_id}/payments` — record payment
- `GET /api/service-requests/{request_id}/payments` — list payments
- `GET /api/service-requests/{request_id}/financial-summary` — quoted_price, total_paid, balance_due, commission (if ticketing)

### 5.4 Finance Integration — Auto-Create Income Entry

When ticketing request reaches `completed` status **and** `sell_price` is set:
- Auto-create `income_entries` row:
  - `amount = sell_price`
  - `category = "Ticketing: {from_city} → {to_city}"`
  - `description = "Ticket #{ticket_number} | Invoice: {invoice_ref} | Buy: {buy_price} | Commission: {commission}"`
  - `request_id = service_request.id`
  - `recorded_by = current_user.id`

When visa/facilitation request receives `full` payment:
- Auto-create `income_entries` row with `amount = quoted_price` (or total_paid)

---

## 6. Telegram Bot Flows

### 6.1 Service Catalogue — Show Category + Requirements + Prices

**Current:** `show_service_catalogue` shows name, price, description  
**New:** Group by category. For each service show:
- Visa: base_price, estimated_days, requirements count
- Ticketing: buy_price, sell_price, commission (computed), route example
- Facilitation: base_price

**Callback:** `svc:view:{id}` → shows full detail + requirements list + "Create Request" button

### 6.2 Create Service Request — Multi-Step Flow

```
Staff selects service → Bot shows requirements checklist → 
Staff enters quoted_price → 
If ticketing: enters from_city, to_city →
Staff selects/creates customer →
Enters notes →
Confirm → Request created with quoted_price
```

**New flow state keys in `context.user_data`:**
```python
{
    "request_service_id": int,
    "request_service_category": "visa|ticketing|facilitation",
    "request_quoted_price": Decimal,
    "request_from_city": str,      # ticketing only
    "request_to_city": str,        # ticketing only
    "request_customer_id": int,
    "request_notes": str,
}
```

### 6.3 Ticketing Workflow — Secure Ticket & Record Sale

**After request created (status=registered):**
1. Staff works on getting ticket → updates status to `in_progress`
2. When ticket secured: **new bot action** "Record Ticket Details"
   - Enters: ticket_number, buy_price, sell_price, invoice_ref
   - Bot validates: sell_price >= buy_price
   - Updates request with ticketing fields
   - Commission auto-computed
3. Customer confirms purchase → Staff records payment
   - Bot shows: "Quoted: 135,000 | Buy: 120,000 | Commission: 15,000"
   - Payment flow: deposit / full
4. On `full` payment + `completed` status → auto-create income_entry

**Negotiation support:** Staff can update `sell_price` before payment (commission recalculates). Bot shows: "Commission changed from 15,000 → 5,000 ETB"

### 6.4 Payment Recording — Linked to Request

**Bot flow:** "Record Payment" on request detail
- Enters amount, type (deposit/full), method, reference
- Shows running balance: "Quoted: 3,200 | Paid: 1,500 | Due: 1,700"
- On full payment: offers to auto-complete request

### 6.5 Progress View — Unified Timeline

**New command:** `/progress {request_id}` or button "View Progress" on request detail

**Shows chronological timeline:**
- Requirements checklist (with ✅/❌ from staff)
- Quoted price set
- Ticketing details added (buy/sell/commission)
- Status changes (registered → in_progress → ready → completed)
- Payments received (deposit 1,500 → full 1,700)
- Notes added
- Income entry created (finance)

**Any staff** with `requests.read` can view. Assignee or `requests.manage` can edit.

---

## 7. Migration Plan (5 SQL Files)

### Migration 006: Service Categories & Pricing
```sql
-- 006_service_categories_pricing.sql
BEGIN;
CREATE TYPE service_category AS ENUM ('visa', 'ticketing', 'facilitation');
ALTER TABLE services ADD COLUMN category service_category NOT NULL DEFAULT 'facilitation';
ALTER TABLE services RENAME COLUMN price TO base_price;
ALTER TABLE services ADD COLUMN buy_price NUMERIC(14,2) CHECK (buy_price IS NULL OR buy_price >= 0);
ALTER TABLE services ADD COLUMN sell_price NUMERIC(14,2) CHECK (sell_price IS NULL OR sell_price >= 0);
-- Backfill: existing services become 'facilitation', base_price = old price
COMMIT;
```

### Migration 007: Service Request Quoted Price + Ticketing Fields
```sql
-- 007_request_quoted_price_ticketing.sql
BEGIN;
ALTER TABLE service_requests ADD COLUMN quoted_price NUMERIC(14,2) NOT NULL DEFAULT 0 CHECK (quoted_price >= 0);
ALTER TABLE service_requests ADD COLUMN from_city TEXT;
ALTER TABLE service_requests ADD COLUMN to_city TEXT;
ALTER TABLE service_requests ADD COLUMN ticket_number TEXT;
ALTER TABLE service_requests ADD COLUMN invoice_ref TEXT;
ALTER TABLE service_requests ADD COLUMN buy_price NUMERIC(14,2) CHECK (buy_price IS NULL OR buy_price >= 0);
ALTER TABLE service_requests ADD COLUMN sell_price NUMERIC(14,2) CHECK (sell_price IS NULL OR sell_price >= 0);
CREATE INDEX idx_requests_ticket_number ON service_requests(ticket_number) WHERE ticket_number IS NOT NULL;
-- Backfill: quoted_price = price_snapshot for existing requests
UPDATE service_requests SET quoted_price = price_snapshot WHERE quoted_price = 0;
COMMIT;
```

### Migration 008: Service Request Payments
```sql
-- 008_request_payments.sql
BEGIN;
CREATE TABLE service_request_payments (
    id BIGSERIAL PRIMARY KEY,
    request_id BIGINT NOT NULL REFERENCES service_requests(id) ON DELETE CASCADE,
    organization_id BIGINT NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    amount NUMERIC(14,2) NOT NULL CHECK (amount > 0),
    currency CHAR(3) NOT NULL DEFAULT 'ETB' CHECK (currency = 'ETB'),
    payment_type TEXT NOT NULL CHECK (payment_type IN ('deposit', 'full', 'partial', 'refund')),
    payment_method TEXT NOT NULL DEFAULT 'cash' CHECK (payment_method IN ('cash', 'bank_transfer', 'card', 'mobile_money', 'other')),
    reference TEXT,
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    recorded_by BIGINT REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_payments_request ON service_request_payments(request_id, received_at DESC);
CREATE INDEX idx_payments_org_date ON service_request_payments(organization_id, received_at DESC);
COMMIT;
```

### Migration 009: Finance Link to Requests
```sql
-- 009_finance_request_link.sql
BEGIN;
ALTER TABLE income_entries ADD COLUMN request_id BIGINT REFERENCES service_requests(id) ON DELETE SET NULL;
CREATE INDEX idx_income_request ON income_entries(request_id) WHERE request_id IS NOT NULL;
COMMIT;
```

### Migration 010: Permissions for New Actions
```sql
-- 010_permissions_travel_agency.sql
BEGIN;
INSERT INTO permissions (code, description) VALUES
    ('services.manage_categories', 'Manage service categories and pricing'),
    ('requests.manage_ticketing', 'Record ticket buy/sell prices and ticket numbers'),
    ('requests.manage_payments', 'Record payments on service requests'),
    ('finance.view_request_link', 'View finance entries linked to requests')
ON CONFLICT (code) DO NOTHING;

-- company_admin gets all
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM roles r CROSS JOIN permissions p
WHERE r.name = 'company_admin' ON CONFLICT DO NOTHING;

-- staff gets ticketing + payments
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code IN (
    'requests.manage_ticketing', 'requests.manage_payments'
) WHERE r.name = 'staff' ON CONFLICT DO NOTHING;

-- finance_manager gets finance.view_request_link
INSERT INTO role_permissions (role_id, permission_id)
SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = 'finance.view_request_link'
WHERE r.name = 'finance_manager' ON CONFLICT DO NOTHING;
COMMIT;
```

---

## 8. Bot Command Additions

| Command | Description |
|---------|-------------|
| `/progress <request_id>` | View unified timeline for request |
| `/ticket <request_id>` | Quick access to ticketing details (if ticketing) |
| `/payments <request_id>` | List payments for request |

---

## 9. Acceptance Criteria (Done Definition)

| # | Scenario | Expected |
|---|----------|----------|
| 1 | Admin creates "Indian Visa" service (category=visa, base_price=2000) | Service appears in Visa category, shows base_price=2,000, requirements listable |
| 2 | Admin creates "Addis → Dubai" service (category=ticketing, buy_price=120000, sell_price=135000) | Service shows buy=120K, sell=135K, commission=15K |
| 3 | Staff creates request for Indian Visa, quotes 3200 ETB | Request.quoted_price=3200, price_snapshot=3200, requirements shown |
| 4 | Staff creates ticketing request Addis→Dubai, quotes 135000 | Request has from_city="Addis", to_city="Dubai", quoted_price=135000 |
| 5 | Staff records ticket details: ticket_number=ET123, buy=120000, sell=135000, inv=INV-001 | Request updated, commission=15000 computed, audit logged |
| 6 | Staff records deposit 50000 on request | Payment created, request.total_paid=50000, balance=85000 |
| 7 | Staff records full payment 85000, marks completed | Payment created, income_entry auto-created (amount=135000, category=Ticketing, request_id linked) |
| 8 | Another staff opens request → sees full timeline | Timeline shows: requirements, quote, ticket details, payments, status changes, income entry |
| 9 | Staff negotiates commission: updates sell_price to 125000 before payment | Commission recalculates to 5000, audit shows change |
| 10 | Visa request receives full payment 3200 | Income entry auto-created (amount=3200, category=Visa, request_id linked) |

---

## 10. Implementation Order (Suggested)

| Phase | Tasks | Est. Effort |
|-------|-------|-------------|
| 1 | Migrations 006-010 + schema updates | 2-3 hrs |
| 2 | Service CRUD with category + pricing | 2 hrs |
| 3 | Service request create with quoted_price + ticketing fields | 2 hrs |
| 4 | Ticketing update endpoint + commission logic | 1.5 hrs |
| 5 | Payments CRUD + financial summary | 2 hrs |
| 6 | Finance auto-create on completion | 1 hr |
| 7 | Progress timeline endpoint | 1.5 hrs |
| 8 | Bot flows: catalogue grouped by category | 2 hrs |
| 9 | Bot flow: create request with quoted_price + ticketing | 3 hrs |
| 10 | Bot flow: record ticket details + payment | 2 hrs |
| 11 | Bot flow: progress timeline view | 1.5 hrs |
| 12 | Integration testing + edge cases | 3 hrs |

**Total: ~25-30 hours**

---

## 11. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Category change on service with existing requests | Data inconsistency | Block category change if requests exist (API validation) |
| Commission negative (sell < buy) | Financial loss | DB CHECK + API validation + bot confirmation |
| Duplicate ticket_number | Confusion | Unique partial index on ticket_number |
| Payment exceeds quoted_price | Overpayment | Warn in bot, allow but flag in finance summary |
| Concurrent status + payment updates | Race condition | Use `FOR UPDATE` on request row (already done in status update) |
| Staff forgets to link payment to request | Orphan finance entries | Bot forces request_id on payment; income_entry auto-links |

---

## 12. Files to Modify / Create

| File | Change Type |
|------|-------------|
| `backend/migrations/006_service_categories_pricing.sql` | New |
| `backend/migrations/007_request_quoted_price_ticketing.sql` | New |
| `backend/migrations/008_request_payments.sql` | New |
| `backend/migrations/009_finance_request_link.sql` | New |
| `backend/migrations/010_permissions_travel_agency.sql` | New |
| `backend/app/schemas.py` | Modify (new schemas, enums) |
| `backend/app/service_routes.py` | Modify (category, pricing, validation) |
| `backend/app/request_routes.py` | Modify (quoted_price, ticketing, payments, progress) |
| `backend/app/telegram_routes.py` | Modify (bot endpoints for ticketing, payments) |
| `backend/app/telegram_bot/api_client.py` | Modify (new API methods) |
| `backend/app/telegram_bot/handlers.py` | Modify (new flows, callbacks, states) |
| `backend/app/telegram_bot/bot.py` | Modify (new command handlers) |
| `backend/app/config.py` | No change |

---

## 13. Open Questions (Decide Before Implementation)

1. **Service category required at creation?** Yes (default 'facilitation' for back-compat)
2. **Can a service change category later?** Only if zero requests reference it
3. **Visa services: estimated_days required?** Optional, but recommended for SLAs
4. **Payment `received_at` backdate allowed?** Yes (for manual entry), default = now
5. **Commission visible to customer?** No — internal only (bot shows to staff only)
6. **Partial refund workflow?** Defer to v2 (refund payment_type exists but no flow)
7. **Multiple payments per request?** Yes — deposit + full + partials all tracked
8. **Facilitation services need custom fields?** No — base_price + requirements only

---

**Next Step:** Confirm scope, then I'll file as GitHub issue and optionally spawn implementation agent.