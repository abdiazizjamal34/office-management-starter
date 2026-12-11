from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.database import get_connection
from app.dependencies import current_user, require_permission, require_roles
from app.schemas import (
    DepartmentCreate, EmployeeCreate, FinancialEntryCreate, LoginInput, TokenOutput,
)
from app.security import create_access_token, verify_password
from app.telegram_routes import router as telegram_router
from app.service_routes import router as service_router
from app.customer_routes import router as customer_router
from app.request_routes import router as request_router
from app.ticket_routes import router as ticket_router
from app.telegram_ticket_routes import router as telegram_ticket_router
app = FastAPI(title="Office Management Platform API", version="0.1.0")
app.include_router(telegram_router)
app.include_router(service_router)
app.include_router(customer_router)
app.include_router(request_router)
app.include_router(ticket_router)
app.include_router(telegram_ticket_router)


@app.get("/telegram/staff-setup", include_in_schema=False)
def telegram_staff_setup_page():
    page = Path(__file__).resolve().parent / "static" / "staff_setup.html"
    return FileResponse(page, media_type="text/html")
# Set explicit production origins before deployment. Do not use wildcard origins
# with credentialed browser authentication.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-Platform-Bot-Secret"],
)


@app.get("/health")
def health():
    with get_connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok", "database": "connected"}


@app.post("/api/auth/login", response_model=TokenOutput)
def login(data: LoginInput):
    with get_connection() as conn:
        user = conn.execute(
            """SELECT id, password_hash, organization_id, is_active
               FROM users WHERE LOWER(email) = LOWER(%s)""",
            (data.email.strip(),),
        ).fetchone()
        if not user or not user["is_active"] or not user["password_hash"]:
            raise HTTPException(status_code=401, detail="Invalid email or password")
        if not verify_password(data.password, user["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password")
    return {"access_token": create_access_token(user["id"], user["organization_id"])}


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)):
    return {
        "id": user["id"], "telegram_id": user["telegram_id"],
        "full_name": user["full_name"], "email": user["email"],
        "organization_id": user["organization_id"], "roles": user["roles"],
    }


@app.get("/api/departments")
def list_departments(user: dict = Depends(require_permission("departments.read"))):
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT id, name, description, is_active, created_at
               FROM departments WHERE organization_id = %s ORDER BY name""",
            (user["organization_id"],),
        ).fetchall()
    return rows


@app.post("/api/departments", status_code=status.HTTP_201_CREATED)
def create_department(
    data: DepartmentCreate,
    user: dict = Depends(require_roles("company_admin", "department_manager")),
):
    try:
        with get_connection() as conn:
            row = conn.execute(
                """INSERT INTO departments (organization_id, name, description)
                   VALUES (%s, %s, %s)
                   RETURNING id, name, description, is_active, created_at""",
                (user["organization_id"], data.name.strip(), data.description.strip()),
            ).fetchone()
            conn.execute(
                """INSERT INTO audit_logs
                   (organization_id, actor_user_id, action, entity_type, entity_id)
                   VALUES (%s, %s, 'department.created', 'department', %s)""",
                (user["organization_id"], user["id"], str(row["id"])),
            )
            return row
    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "23505":
            raise HTTPException(status_code=409, detail="Department already exists")
        raise


@app.get("/api/employees")
def list_employees(user: dict = Depends(require_permission("employees.read"))):
    with get_connection() as conn:
        return conn.execute(
            """SELECT e.id, e.user_id, e.department_id, e.employee_number,
                      e.job_title, e.phone, e.hire_date, e.employment_status,
                      e.created_at, u.full_name, d.name AS department_name
               FROM employees e
               LEFT JOIN users u ON u.id = e.user_id
               LEFT JOIN departments d ON d.id = e.department_id
               WHERE e.organization_id = %s ORDER BY e.created_at DESC""",
            (user["organization_id"],),
        ).fetchall()


@app.post("/api/employees", status_code=status.HTTP_201_CREATED)
def create_employee(
    data: EmployeeCreate,
    user: dict = Depends(require_roles("company_admin", "hr_manager")),
):
    with get_connection() as conn:
        if data.user_id is not None:
            linked_user = conn.execute(
                "SELECT id FROM users WHERE id = %s AND organization_id = %s",
                (data.user_id, user["organization_id"]),
            ).fetchone()
            if not linked_user:
                raise HTTPException(status_code=404, detail="Linked user not found in this company")
        if data.department_id is not None:
            department = conn.execute(
                "SELECT id FROM departments WHERE id = %s AND organization_id = %s AND is_active = TRUE",
                (data.department_id, user["organization_id"]),
            ).fetchone()
            if not department:
                raise HTTPException(status_code=404, detail="Department not found in this company")
        try:
            row = conn.execute(
                """INSERT INTO employees
                   (organization_id, user_id, department_id, employee_number, job_title, phone, hire_date)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   RETURNING id, user_id, department_id, employee_number, job_title,
                             phone, hire_date, employment_status, created_at""",
                (user["organization_id"], data.user_id, data.department_id,
                 data.employee_number.strip(), data.job_title.strip(), data.phone, data.hire_date),
            ).fetchone()
            conn.execute(
                """INSERT INTO audit_logs
                   (organization_id, actor_user_id, action, entity_type, entity_id)
                   VALUES (%s, %s, 'employee.created', 'employee', %s)""",
                (user["organization_id"], user["id"], str(row["id"])),
            )
            return row
        except Exception as exc:
            if getattr(exc, "sqlstate", None) == "23505":
                raise HTTPException(status_code=409, detail="Employee number or linked user already exists")
            raise


def create_financial_entry(table: str, date_column: str, data: FinancialEntryCreate, user: dict):
    # table/date_column are fixed internal constants, never user input.
    with get_connection() as conn:
        row = conn.execute(
            f"""INSERT INTO {table}
               (organization_id, amount, currency, category, description, recorded_by)
               VALUES (%s, %s, 'ETB', %s, %s, %s)
               RETURNING id, amount, currency, category, description, created_at""",
            (user["organization_id"], data.amount, data.category.strip(),
             data.description.strip(), user["id"]),
        ).fetchone()
        conn.execute(
            """INSERT INTO audit_logs
               (organization_id, actor_user_id, action, entity_type, entity_id)
               VALUES (%s, %s, %s, %s, %s)""",
            (user["organization_id"], user["id"], f"{table}.created", table, str(row["id"])),
        )
        return row


@app.post("/api/finance/income", status_code=status.HTTP_201_CREATED)
def add_income(data: FinancialEntryCreate, user: dict = Depends(require_roles("company_admin", "finance_manager", "accountant"))):
    return create_financial_entry("income_entries", "received_at", data, user)


@app.post("/api/finance/expenses", status_code=status.HTTP_201_CREATED)
def add_expense(data: FinancialEntryCreate, user: dict = Depends(require_roles("company_admin", "finance_manager", "accountant"))):
    return create_financial_entry("expense_entries", "paid_at", data, user)
