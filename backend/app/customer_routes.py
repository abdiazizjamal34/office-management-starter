
import json
import re

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database import get_connection
from app.dependencies import require_permission
from app.schemas import CustomerCreate

router = APIRouter(prefix="/api/customers", tags=["Customers"])


def normalize_phone(phone: str) -> str:
    """Normalize Ethiopian mobile numbers to international format."""

    value = phone.strip()

    # Keep only digits and an optional leading plus.
    if value.startswith("+"):
        digits = re.sub(r"\D", "", value[1:])
    else:
        digits = re.sub(r"\D", "", value)

    # Ethiopian local format: 0912345678 or 0712345678.
    if len(digits) == 10 and digits.startswith(("09", "07")):
        return "+251" + digits[1:]

    # Ethiopian international format without plus: 251912345678.
    if len(digits) == 12 and digits.startswith("251"):
        return "+" + digits

    # International E.164 format.
    if value.startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits

    raise HTTPException(
        status_code=422,
        detail="Invalid phone number. Use an Ethiopian mobile number or international format.",
    )


def write_customer_audit(conn, user, customer_id: int, action: str):
    conn.execute(
        """
        INSERT INTO audit_logs (
            organization_id,
            actor_user_id,
            action,
            entity_type,
            entity_id,
            details
        )
        VALUES (%s, %s, %s, 'customer', %s, %s::jsonb)
        """,
        (
            user["organization_id"],
            user["id"],
            action,
            str(customer_id),
            json.dumps({}),
        ),
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_or_find_customer(
    payload: CustomerCreate,
    user: dict = Depends(require_permission("customers.manage")),
):
    organization_id = user["organization_id"]
    phone = normalize_phone(payload.phone)

    with get_connection() as conn:
        customer = conn.execute(
            """
            INSERT INTO customers (
                organization_id,
                full_name,
                phone,
                email
            )
            VALUES (%s, %s, %s, %s)

            ON CONFLICT (organization_id, phone)
            DO UPDATE SET
                updated_at = NOW()

            RETURNING
                id,
                full_name,
                phone,
                email,
                created_at,
                (xmax = 0) AS was_created
            """,
            (
                organization_id,
                payload.full_name.strip(),
                phone,
                payload.email.strip() if payload.email else None,
            ),
        ).fetchone()

        if customer["was_created"]:
            write_customer_audit(
                conn,
                user,
                customer["id"],
                "customer.created",
            )

        result = dict(customer)
        result.pop("was_created", None)
        result["existing_customer"] = not customer["was_created"]

        return result


@router.get("")
def list_customers(
    search: str | None = Query(default=None, max_length=150),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(require_permission("customers.read")),
):
    organization_id = user["organization_id"]

    with get_connection() as conn:
        if search:
            search_value = search.strip()

            # Try phone normalization; if the search isn't a valid
            # phone number, search by name instead.
            try:
                phone = normalize_phone(search_value)
            except HTTPException:
                phone = None

            if phone:
                rows = conn.execute(
                    """
                    SELECT id, full_name, phone, email, created_at
                    FROM customers
                    WHERE organization_id = %s
                      AND phone = %s
                    ORDER BY created_at DESC
                    LIMIT %s OFFSET %s
                    """,
                    (organization_id, phone, limit, offset),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, full_name, phone, email, created_at
                    FROM customers
                    WHERE organization_id = %s
                      AND full_name ILIKE %s
                    ORDER BY full_name
                    LIMIT %s OFFSET %s
                    """,
                    (
                        organization_id,
                        f"%{search_value}%",
                        limit,
                        offset,
                    ),
                ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, full_name, phone, email, created_at
                FROM customers
                WHERE organization_id = %s
                ORDER BY created_at DESC
                LIMIT %s OFFSET %s
                """,
                (organization_id, limit, offset),
            ).fetchall()

        return rows


@router.get("/{customer_id}")
def get_customer(
    customer_id: int,
    user: dict = Depends(require_permission("customers.read")),
):
    organization_id = user["organization_id"]

    with get_connection() as conn:
        customer = conn.execute(
            """
            SELECT id, full_name, phone, email,
                   phone_verified_at, created_at, updated_at
            FROM customers
            WHERE id = %s AND organization_id = %s
            """,
            (customer_id, organization_id),
        ).fetchone()

        if not customer:
            raise HTTPException(
                status_code=404,
                detail="Customer not found",
            )

        requests = conn.execute(
            """
            SELECT
                id,
                tracking_id,
                service_id,
                service_name_snapshot,
                price_snapshot,
                currency,
                status,
                notes,
                assigned_to,
                created_at,
                updated_at,
                completed_at
            FROM service_requests
            WHERE customer_id = %s
              AND organization_id = %s
            ORDER BY created_at DESC
            """,
            (customer_id, organization_id),
        ).fetchall()

        return {
            "customer": dict(customer),
            "total_requests": len(requests),
            "requests": requests,
        }
