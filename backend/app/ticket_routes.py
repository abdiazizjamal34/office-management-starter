"""
Standalone Ticket Requests API
Independent of service catalog - for ad-hoc airline ticket requests
"""

from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from psycopg.rows import dict_row

from app.dependencies import current_user
from app.database import get_connection
from app.schemas import (
    TicketRequestCreate,
    TicketRequestFinancialSummary,
    TicketRequestOutput,
    TicketRequestPaymentCreate,
    TicketRequestPaymentOutput,
    TicketRequestStatusUpdate,
    TicketRequestUpdate,
)

router = APIRouter(prefix="/ticket-requests", tags=["Ticket Requests"])


# ------------------------------------------------------------
# HELPER FUNCTIONS
# ------------------------------------------------------------

def generate_tracking_id(conn, organization_id: int) -> str:
    """Generate unique 12-digit tracking ID."""
    import random
    for _ in range(10):
        tracking_id = "".join(str(random.randint(0, 9)) for _ in range(12))
        exists = conn.execute(
            "SELECT 1 FROM ticket_requests WHERE tracking_id = %s AND organization_id = %s",
            (tracking_id, organization_id),
        ).fetchone()
        if not exists:
            return tracking_id
    raise HTTPException(500, "Failed to generate unique tracking ID")


def get_ticket_or_404(conn, ticket_id: int, organization_id: int):
    ticket = conn.execute(
        """
        SELECT *
        FROM ticket_requests
        WHERE id = %s AND organization_id = %s
        """,
        (ticket_id, organization_id),
    ).fetchone()
    if not ticket:
        raise HTTPException(404, "Ticket request not found")
    return ticket


def write_ticket_audit(conn, actor_id: int, organization_id: int, ticket_id: int, action: str, details: dict):
    conn.execute(
        """
        INSERT INTO audit_logs (organization_id, actor_user_id, action, entity_type, entity_id, details)
        VALUES (%s, %s, %s, 'ticket_request', %s, %s::jsonb)
        """,
        (organization_id, actor_id, action, str(ticket_id), details),
    )


def write_ticket_status_history(conn, ticket_id: int, organization_id: int, prev_status: str | None, new_status: str, changed_by: int, note: str):
    conn.execute(
        """
        INSERT INTO ticket_status_history (ticket_id, organization_id, previous_status, new_status, changed_by, note)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (ticket_id, organization_id, prev_status, new_status, changed_by, note),
    )


# ------------------------------------------------------------
# CREATE TICKET REQUEST
# ------------------------------------------------------------

@router.post("", status_code=status.HTTP_201_CREATED, response_model=TicketRequestOutput)
def create_ticket_request(
    payload: TicketRequestCreate,
    current_user: Annotated[dict, Depends(current_user)],
):
    user_id = current_user["id"]
    organization_id = current_user["organization_id"]

    with get_connection() as conn:
        # Verify customer exists
        customer = conn.execute(
            """
            SELECT id, full_name, phone
            FROM customers
            WHERE id = %s AND organization_id = %s
            """,
            (payload.customer_id, organization_id),
        ).fetchone()
        if not customer:
            raise HTTPException(404, "Customer not found")

        tracking_id = generate_tracking_id(conn, organization_id)

        ticket = conn.execute(
            """
            INSERT INTO ticket_requests (
                organization_id,
                tracking_id,
                customer_id,
                customer_name_snapshot,
                customer_phone_snapshot,
                from_city,
                to_city,
                travel_date,
                buy_price,
                sell_price,
                currency,
                status,
                notes,
                airline_pnr,
                ticket_number,
                created_by
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'ETB', 'quoted', %s, %s, %s, %s)
            RETURNING *
            """,
            (
                organization_id,
                tracking_id,
                customer["id"],
                customer["full_name"],
                customer["phone"],
                payload.from_city.strip(),
                payload.to_city.strip(),
                payload.travel_date,
                payload.buy_price,
                payload.sell_price,
                payload.notes.strip(),
                payload.airline_pnr,
                payload.ticket_number,
                user_id,
            ),
        ).fetchone()

        write_ticket_status_history(
            conn, ticket["id"], organization_id, None, "quoted", user_id, "Ticket request created"
        )
        write_ticket_audit(
            conn, user_id, organization_id, ticket["id"], "ticket_request.created",
            {"customer_id": customer["id"], "route": f"{payload.from_city} → {payload.to_city}", "source": "api"}
        )

    return dict(ticket)


# ------------------------------------------------------------
# LIST TICKET REQUESTS
# ------------------------------------------------------------

@router.get("", response_model=list[TicketRequestOutput])
def list_ticket_requests(
    current_user: Annotated[dict, Depends(current_user)],
    status_filter: str | None = Query(None, alias="status"),
    customer_id: int | None = None,
    from_city: str | None = None,
    to_city: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    organization_id = current_user["organization_id"]

    conditions = ["organization_id = %s"]
    params = [organization_id]

    if status_filter:
        conditions.append("status = %s")
        params.append(status_filter)
    if customer_id:
        conditions.append("customer_id = %s")
        params.append(customer_id)
    if from_city:
        conditions.append("from_city ILIKE %s")
        params.append(f"%{from_city}%")
    if to_city:
        conditions.append("to_city ILIKE %s")
        params.append(f"%{to_city}%")
    if date_from:
        conditions.append("travel_date >= %s")
        params.append(date_from)
    if date_to:
        conditions.append("travel_date <= %s")
        params.append(date_to)

    where_clause = " AND ".join(conditions)
    params.extend([limit, offset])

    with get_connection() as conn:
        tickets = conn.execute(
            f"""
            SELECT *
            FROM ticket_requests
            WHERE {where_clause}
            ORDER BY created_at DESC
            LIMIT %s OFFSET %s
            """,
            params,
        ).fetchall()

    return [dict(t) for t in tickets]


# ------------------------------------------------------------
# GET TICKET REQUEST DETAILS
# ------------------------------------------------------------

@router.get("/{ticket_id}", response_model=TicketRequestOutput)
def get_ticket_request(
    ticket_id: int,
    current_user: Annotated[dict, Depends(current_user)],
):
    organization_id = current_user["organization_id"]

    with get_connection() as conn:
        ticket = get_ticket_or_404(conn, ticket_id, organization_id)
        return dict(ticket)


# ------------------------------------------------------------
# UPDATE TICKET REQUEST (all fields editable)
# ------------------------------------------------------------

@router.patch("/{ticket_id}", response_model=TicketRequestOutput)
def update_ticket_request(
    ticket_id: int,
    payload: TicketRequestUpdate,
    current_user: Annotated[dict, Depends(current_user)],
):
    organization_id = current_user["organization_id"]
    user_id = current_user["id"]

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(400, "No update fields provided")

    with get_connection() as conn:
        ticket = get_ticket_or_404(conn, ticket_id, organization_id)

        # Track status change
        old_status = ticket["status"]
        new_status = changes.get("status")

        assignments = []
        values = []

        field_map = {
            "from_city": "from_city",
            "to_city": "to_city",
            "travel_date": "travel_date",
            "buy_price": "buy_price",
            "sell_price": "sell_price",
            "notes": "notes",
            "airline_pnr": "airline_pnr",
            "ticket_number": "ticket_number",
            "status": "status",
        }

        for field, value in changes.items():
            column = field_map.get(field)
            if not column:
                continue
            assignments.append(f"{column} = %s")
            values.append(value)

        if not assignments:
            raise HTTPException(400, "No valid update fields provided")

        assignments.append("updated_at = NOW()")
        values.extend([ticket_id, organization_id])

        row = conn.execute(
            f"""
            UPDATE ticket_requests
            SET {", ".join(assignments)}
            WHERE id = %s AND organization_id = %s
            RETURNING *
            """,
            values,
        ).fetchone()

        # Handle status change
        if new_status and new_status != old_status:
            write_ticket_status_history(conn, ticket_id, organization_id, old_status, new_status, user_id, "")
            if new_status in ("cancelled", "refunded", "issued"):
                conn.execute(
                    "UPDATE ticket_requests SET completed_at = NOW() WHERE id = %s",
                    (ticket_id,),
                )

        write_ticket_audit(
            conn, user_id, organization_id, ticket_id, "ticket_request.updated",
            {"changes": list(changes.keys()), "source": "api"}
        )

    return dict(row)


# ------------------------------------------------------------
# UPDATE TICKET STATUS
# ------------------------------------------------------------

@router.patch("/{ticket_id}/status", response_model=TicketRequestOutput)
def update_ticket_status(
    ticket_id: int,
    payload: TicketRequestStatusUpdate,
    current_user: Annotated[dict, Depends(current_user)],
):
    organization_id = current_user["organization_id"]
    user_id = current_user["id"]

    with get_connection() as conn:
        ticket = get_ticket_or_404(conn, ticket_id, organization_id)
        old_status = ticket["status"]
        new_status = payload.status

        if old_status == new_status:
            raise HTTPException(400, f"Ticket already has status '{new_status}'")

        # Validate transitions
        valid_transitions = {
            "quoted": ["booked", "cancelled"],
            "booked": ["issued", "cancelled", "quoted"],  # can go back to quoted if price changes
            "issued": ["cancelled", "refunded", "rebooked"],
            "cancelled": ["quoted", "rebooked"],  # rebook = create new from cancelled
            "refunded": ["rebooked"],
            "rebooked": ["booked", "cancelled"],
        }

        if new_status not in valid_transitions.get(old_status, []):
            raise HTTPException(
                422,
                f"Invalid status transition: {old_status} → {new_status}. Allowed: {valid_transitions.get(old_status, [])}"
            )

        row = conn.execute(
            """
            UPDATE ticket_requests
            SET status = %s, updated_at = NOW(),
                completed_at = CASE WHEN %s IN ('cancelled', 'refunded', 'issued') THEN NOW() ELSE completed_at END
            WHERE id = %s AND organization_id = %s
            RETURNING *
            """,
            (new_status, new_status, ticket_id, organization_id),
        ).fetchone()

        write_ticket_status_history(conn, ticket_id, organization_id, old_status, new_status, user_id, payload.note.strip())
        write_ticket_audit(
            conn, user_id, organization_id, ticket_id, "ticket_request.status_changed",
            {"previous_status": old_status, "new_status": new_status, "note": payload.note.strip()}
        )

    return dict(row)


# ------------------------------------------------------------
# FINANCIAL SUMMARY
# ------------------------------------------------------------

@router.get("/{ticket_id}/financial-summary", response_model=TicketRequestFinancialSummary)
def get_ticket_financial_summary(
    ticket_id: int,
    current_user: Annotated[dict, Depends(current_user)],
):
    organization_id = current_user["organization_id"]

    with get_connection() as conn:
        ticket = get_ticket_or_404(conn, ticket_id, organization_id)

        total_paid = conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0) as total
            FROM ticket_payments
            WHERE ticket_id = %s AND organization_id = %s
            """,
            (ticket_id, organization_id),
        ).fetchone()

    paid = total_paid["total"] if total_paid else Decimal("0")
    balance_due = ticket["sell_price"] - paid

    return TicketRequestFinancialSummary(
        ticket_id=ticket_id,
        buy_price=ticket["buy_price"],
        sell_price=ticket["sell_price"],
        commission=ticket["commission"],
        total_paid=paid,
        balance_due=balance_due,
        currency=ticket["currency"],
    )


# ------------------------------------------------------------
# PAYMENTS
# ------------------------------------------------------------

@router.post("/{ticket_id}/payments", status_code=status.HTTP_201_CREATED, response_model=TicketRequestPaymentOutput)
def record_ticket_payment(
    ticket_id: int,
    payload: TicketRequestPaymentCreate,
    current_user: Annotated[dict, Depends(current_user)],
):
    organization_id = current_user["organization_id"]
    user_id = current_user["id"]

    with get_connection() as conn:
        ticket = get_ticket_or_404(conn, ticket_id, organization_id)

        payment = conn.execute(
            """
            INSERT INTO ticket_payments (
                organization_id,
                ticket_id,
                customer_id,
                amount,
                currency,
                method,
                reference,
                note,
                received_by,
                received_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, COALESCE(%s, NOW()))
            RETURNING *
            """,
            (
                organization_id,
                ticket_id,
                ticket["customer_id"],
                payload.amount,
                payload.currency,
                payload.method,
                payload.reference,
                payload.note,
                user_id,
                payload.received_at,
            ),
        ).fetchone()

        write_ticket_audit(
            conn, user_id, organization_id, ticket_id, "ticket_request.payment_recorded",
            {"amount": str(payload.amount), "method": payload.method, "source": "api"}
        )

    return dict(payment)


@router.get("/{ticket_id}/payments", response_model=list[TicketRequestPaymentOutput])
def list_ticket_payments(
    ticket_id: int,
    current_user: Annotated[dict, Depends(current_user)],
):
    organization_id = current_user["organization_id"]

    with get_connection() as conn:
        get_ticket_or_404(conn, ticket_id, organization_id)

        payments = conn.execute(
            """
            SELECT *
            FROM ticket_payments
            WHERE ticket_id = %s AND organization_id = %s
            ORDER BY received_at DESC
            """,
            (ticket_id, organization_id),
        ).fetchall()

    return [dict(p) for p in payments]