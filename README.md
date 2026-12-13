# Office Management Platform — Milestone 1 (fresh database)

This starter creates a separate FastAPI backend and a **new, empty PostgreSQL database** for the Office Management Platform. It is configured for one company, ETB, and an organization ID that leaves room for future expansion.

## Safety and compatibility

- Keep the existing Telegram bot database unchanged. Do not point the bot at the new database.
- The migration in `backend/migrations/001_platform_foundation.sql` is a **fresh-install migration** for an empty database. It creates the platform's own `users`, roles, departments, employees, audit and finance tables.
- This fresh database starts without the old bot's users, services, customers or service requests. We can integrate or import those records later as a separate, controlled step.
- Keep the existing Telegram `bot.py`, `db.py`, and its database connection unchanged.
- Never copy the old `.env` into this project. Rotate any credentials or bot token that may have been exposed.

## 1. Prepare backend (Windows PowerShell)

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set `DATABASE_URL` to the **new** database, not the Telegram bot database. Set a unique JWT secret of at least 32 characters. Keep `.env` out of Git.

## 2. Back up and validate the old bot database

Use `pg_dump -Fc` to create a custom-format backup. Then list its contents and, ideally, restore it to a temporary validation database before proceeding. See the step-by-step Windows instructions provided with this starter.

## 3. Create the new database

Create a dedicated PostgreSQL login and an empty database owned by that login. Example names:

- Database: `office_management_dev`
- Login: `office_app_user`

Do not reuse the Telegram bot database name or database credentials.

## 4. Apply fresh-install migration

From the `backend` directory, run in PowerShell:

```powershell
psql "host=localhost port=5432 dbname=office_management_dev user=office_app_user" `
  -v ON_ERROR_STOP=1 `
  -v company_name="Your Company" `
  -v company_slug="your-company" `
  -f migrations/001_platform_foundation.sql
```

Enter the new database user's password if prompted. The migration must complete without errors.

## 5. Create the first web administrator

```powershell
python scripts/create_admin.py admin@yourcompany.com "Company Administrator"
```

Enter a unique password of at least 12 characters when prompted. This creates a web administrator in the new database; an existing Telegram account is not required.

## 6. Start and test the API

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

- Health: `http://127.0.0.1:8000/health`
- API docs: `http://127.0.0.1:8000/docs`

Initial endpoints: login, current user, departments, employees, and basic ETB income/expense capture.

## 7. Run the Telegram Bot

The bot connects to the FastAPI backend and provides a complete management interface via Telegram.

```powershell
python scripts/run_telegram_bot.py
```

**Available bot commands:**
- `/start` — Open the main menu
- `/menu` — Show the main menu
- `/help` — Show help
- `/health` — Check API availability
- `/link CODE` — Link your Telegram account
- `/me` — View your profile
- `/progress <request_id>` — View request progress timeline
- `/ticket <request_id>` — Record ticket details for a service request
- `/payments <request_id>` — Show payments for a request

## Features

### Service Management
- Create, view, and edit services (Visa, Ticketing, Facilitation categories)
- Ticketing services support buy/sell prices with automatic commission calculation
- Category-based pricing and display

### Customer Management
- Search customers by name or phone
- Add new customers with contact details
- Phone number deduplication

### Service Requests
- Create requests by selecting a service and customer
- Quoted price entry
- Status tracking (registered → in_progress → ready → completed)
- Progress timeline with history
- Payment recording (deposit, full, partial, refund)
- Ticket details recording for ticketing services

### Ticket Requests (Standalone)
- Create ticket requests with customer selection via **inline keyboard**
- **Selectable & searchable customers** — pick from list, search, or create new
- Route management (departure → destination cities)
- Buy/sell pricing with commission
- Travel date, airline PNR, ticket number tracking
- Status workflow (quoted → booked → issued → cancelled/refunded/rebooked)
- Financial summary with payments tracking
- Payment recording with method and reference

### Staff Management
- Create staff accounts with role-based permissions
- Department assignment
- Telegram invitation links for onboarding
- Edit pending staff Telegram usernames

### Finance
- Income and expense entry
- Categorized financial tracking
- Per-request financial summaries

## Bot UX Improvements (Recent)

- **Ticket Edit Menu**: Clear field labels — "Edit Departure City", "Edit Destination City", "Edit Buy Price", "Edit Sell Price", etc.
- **Customer Selection for Tickets**: Inline keyboard with selectable customers, search, and create-new flow (mirrors service requests UX)
- **Consistent navigation**: Main Menu button always available during data entry

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `DATABASE_URL` | Yes | PostgreSQL connection string for the new database |
| `JWT_SECRET` | Yes | At least 32 characters |
| `JWT_ALGORITHM` | No | Default: HS256 |
| `ACCESS_TOKEN_MINUTES` | No | Default: 30 |
| `COMPANY_NAME` | No | Default: My Private Company |
| `COMPANY_SLUG` | No | Default: my-private-company |
| `DEFAULT_CURRENCY` | No | Default: ETB |
| `API_HOST` | No | Default: 127.0.0.1 |
| `API_PORT` | No | Default: 8000 |
| `TELEGRAM_BOT_TOKEN` | Yes | From BotFather |
| `TELEGRAM_LINKING_SECRET` | Yes | Shared secret for account linking |
| `PLATFORM_API_URL` | No | Default: http://127.0.0.1:8000 |
| `TELEGRAM_MINI_APP_URL` | For staff onboarding | HTTPS URL for staff profile setup |
| `LOG_LEVEL` | No | Default: INFO |

## Important limitations before production

This is a foundation starter, not production-complete. Add rate limiting, token refresh/revocation, strict CORS origins, structured logging, comprehensive tests, request-size limits, backup/restore drills, and fine-grained permission checks before public deployment. The current migration grants all defined permissions only to `company_admin`; add other role grants deliberately as those modules are implemented.

## Project Structure

```
office-management-starter/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI app entry point
│   │   ├── config.py               # Settings via pydantic-settings
│   │   ├── database.py             # DB connection pool
│   │   ├── security.py             # JWT auth
│   │   ├── schemas.py              # Pydantic models
│   │   ├── dependencies.py         # FastAPI dependencies
│   │   ├── *_routes.py             # API route modules
│   │   ├── telegram_bot/
│   │   │   ├── bot.py              # Bot setup & handlers registration
│   │   │   ├── handlers.py         # All bot command/callback flows
│   │   │   ├── api_client.py       # HTTP client to FastAPI
│   │   │   └── __init__.py
│   │   └── static/
│   ├── migrations/
│   │   └── *.sql                   # Database migrations
│   ├── scripts/
│   │   ├── create_admin.py
│   │   └── run_telegram_bot.py
│   ├── requirements.txt
│   ├── .env.example
│   └── .env (not in git)
├── SPEC_TRAVEL_AGENCY.md
└── README.md
```

## Development

### Run API with auto-reload
```powershell
cd backend
.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Run Bot
```powershell
cd backend
.venv\Scripts\Activate.ps1
python scripts/run_telegram_bot.py
```

### Run both (separate terminals)
Open two PowerShell windows and run each command above.

## Database Migrations

Migrations are in `backend/migrations/` and must be applied in order:
- `001_platform_foundation.sql` — Core tables (users, roles, departments, employees, audit, finance)
- `002_telegram_account_linking.sql` — Telegram linking
- `003_service_management.sql` — Services, categories, pricing
- `004_phone_number_tracking.sql` — Customer phone tracking
- `005_staff_onboarding.sql` — Staff invitations
- `006_service_categories_pricing.sql` — Service pricing
- `007_request_quoted_price_ticketing.sql` — Quoted prices, ticketing
- `008_request_payments.sql` — Service request payments
- `009_finance_request_link.sql` — Finance-request links
- `010_permissions_travel_agency.sql` — Travel agency permissions
- `011_ticket_requests.sql` — Standalone ticket requests

## License

Internal use only.