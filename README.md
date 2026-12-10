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

## Important limitations before production

This is a foundation starter, not production-complete. Add rate limiting, token refresh/revocation, strict CORS origins, structured logging, comprehensive tests, request-size limits, backup/restore drills, and fine-grained permission checks before public deployment. The current migration grants all defined permissions only to `company_admin`; add other role grants deliberately as those modules are implemented.
