import json
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database import get_connection
from app.dependencies import require_permission
from app.schemas import (
    ServiceCategory,
    ServiceRequestCreate,
    ServiceRequestStatusUpdate,
    ServiceRequestTicketingUpdate,
    ServiceRequestPaymentCreate,
    ServiceRequestFinancialSummary,
)

router = APIRouter(
    prefix="/api/service-requests",
    tags=["Service Requests"],
)


ALLOWED_TRANSITIONS = {
    "registered": {"in_progress", "cancelled"},
    "in_progress": {"ready", "cancelled"},
    "ready": {"in_progress", "completed", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}


def write_request_audit(
    conn,
    user_id: int,
    organization_id: int,
    request_id: int,
    action: str,
    details: dict,
):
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
        VALUES (%s, %s, %s, 'service_request', %s, %s::jsonb)
        """,
        (
            organization_id,
            user_id,
            action,
            str(request_id),
            json.dumps(details),
        ),
    )


def get_service_category(conn, service_id: int, organization_id: int) -> ServiceCategory:
    row = conn.execute(
        "SELECT category FROM services WHERE id = %s AND organization_id = %s",
        (service_id, organization_id),
    ).fetchone()
    return ServiceCategory(row["category"]) if row else ServiceCategory.facilitation


def compute_financials(conn, request_id: int, organization_id: int) -> dict:
    """Compute total_paid, balance_due, and commission for a request."""
    # Total paid
    paid_row = conn.execute(
        """
        SELECT COALESCE(SUM(amount), 0) as total
        FROM service_request_payments
        WHERE request_id = %s AND organization_id = %s AND payment_type != 'refund'
        """,
        (request_id, organization_id),
    ).fetchone()
    total_paid = paid_row["total"] if paid_row else Decimal("0")

    # Refunds
    refund_row = conn.execute(
        """
        SELECT COALESCE(SUM(amount), 0) as total
        FROM service_request_payments
        WHERE request_id = %s AND organization_id = %s AND payment_type = 'refund'
        """,
        (request_id, organization_id),
    ).fetchone()
    total_refunds = refund_row["total"] if refund_row else Decimal("0")

    net_paid = total_paid - total_refunds

    # Get request for quoted_price
    req = conn.execute(
        "SELECT quoted_price, service_id FROM service_requests WHERE id = %s AND organization_id = %s",
        (request_id, organization_id),
    ).fetchone()

    quoted_price = req["quoted_price"] if req else Decimal("0")
    balance_due = quoted_price - net_paid

    # Commission (if ticketing)
    commission = None
    buy_price = None
    sell_price = None
    if req:
        ticketing = conn.execute(
            "SELECT buy_price, sell_price FROM service_requests WHERE id = %s",
            (request_id,),
        ).fetchone()
        if ticketing and ticketing["buy_price"] is not None and ticketing["sell_price"] is not None:
            buy_price = ticketing["buy_price"]
            sell_price = ticketing["sell_price"]
            commission = sell_price - buy_price

    return {
        "quoted_price": quoted_price,
        "total_paid": net_paid,
        "balance_due": balance_due,
        "buy_price": buy_price,
        "sell_price": sell_price,
        "commission": commission,
    }


def get_requirements_for_request(conn, service_id: int, organization_id: int):
    rows = conn.execute(
        """
        SELECT id, service_id, title, description,
               is_required, sort_order, created_at
        FROM service_requirements
        WHERE service_id = %s AND organization_id = %s
        ORDER BY sort_order ASC, id ASC
        """,
        (service_id, organization_id),
    ).fetchall()
    return [dict(row) for row in rows]


def get_payments_for_request(conn, request_id: int, organization_id: int):
    rows = conn.execute(
        """
        SELECT p.*, u.full_name as recorder_name
        FROM service_request_payments p
        LEFT JOIN users u ON u.id = p.recorded_by
        WHERE p.request_id = %s AND p.organization_id = %s
        ORDER BY p.received_at DESC
        """,
        (request_id, organization_id),
    ).fetchall()
    return [dict(row) for row in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_service_request(
    payload: ServiceRequestCreate,
    user: dict = Depends(require_permission("requests.manage")),
):
    organization_id = user["organization_id"]
    user_id = user["id"]

    with get_connection() as conn:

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

        service = conn.execute(
            """
            SELECT id, name, base_price, currency, category
            FROM services
            WHERE id = %s
              AND organization_id = %s
              AND is_active = TRUE
            """,
            (payload.service_id, organization_id),
        ).fetchone()

        if not service:
            raise HTTPException(404, "Active service not found")

        # Validate ticketing fields if service is ticketing
        if service["category"] == "ticketing":
            if not payload.from_city or not payload.to_city:
                raise HTTPException(
                    422,
                    "from_city and to_city are required for ticketing services",
                )

        # Assignment is optional.
        # If supplied, the assignee must be an active staff member
        # in the same organization.
        assigned_to = payload.assigned_to

        if assigned_to is not None:
            assignee = conn.execute(
                """
                SELECT u.id
                FROM users u
                JOIN user_roles ur
                  ON ur.user_id = u.id
                 AND ur.organization_id = u.organization_id
                JOIN roles r ON r.id = ur.role_id
                WHERE u.id = %s
                  AND u.organization_id = %s
                  AND u.is_active = TRUE
                  AND r.name IN (
                      'staff',
                      'department_manager',
                      'company_admin'
                  )
                LIMIT 1
                """,
                (assigned_to, organization_id),
            ).fetchone()

            if not assignee:
                raise HTTPException(
                    422,
                    "Assignee must be an active staff member in your organization",
                )

        request = conn.execute(
            """
            INSERT INTO service_requests (
                organization_id,
                tracking_id,
                customer_id,
                service_id,
                customer_name_snapshot,
                customer_phone_snapshot,
                service_name_snapshot,
                price_snapshot,
                currency,
                quoted_price,
                status,
                notes,
                created_by,
                assigned_to,
                from_city,
                to_city
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, 'registered', %s, %s, %s,
                %s, %s
            )
            RETURNING *
            """,
            (
                organization_id,
                customer["phone"],
                customer["id"],
                service["id"],
                customer["full_name"],
                customer["phone"],
                service["name"],
                service["base_price"],
                service["currency"],
                payload.quoted_price,
                payload.notes.strip(),
                user_id,
                assigned_to,
                payload.from_city,
                payload.to_city,
            ),
        ).fetchone()

        conn.execute(
            """
            INSERT INTO request_status_history (
                request_id,
                organization_id,
                previous_status,
                new_status,
                changed_by,
                note
            )
            VALUES (%s, %s, NULL, 'registered', %s, %s)
            """,
            (
                request["id"],
                organization_id,
                user_id,
                "Request registered",
            ),
        )

        write_request_audit(
            conn,
            user_id,
            organization_id,
            request["id"],
            "service_request.created",
            {
                "customer_id": customer["id"],
                "service_id": service["id"],
                "assigned_to": assigned_to,
                "quoted_price": str(payload.quoted_price),
                "from_city": payload.from_city,
                "to_city": payload.to_city,
            },
        )

        # Add computed fields
        result = dict(request)
        result["service_category"] = service["category"]
        result["total_paid"] = Decimal("0")
        result["balance_due"] = payload.quoted_price
        result["requirements"] = get_requirements_for_request(conn, service["id"], organization_id)

        return result


@router.patch("/{request_id}/ticketing")
def update_service_request_ticketing(
    request_id: int,
    payload: ServiceRequestTicketingUpdate,
    user: dict = Depends(require_permission("requests.manage_ticketing")),
):
    organization_id = user["organization_id"]
    user_id = user["id"]

    with get_connection() as conn:
        request = conn.execute(
            """
            SELECT id, status, service_id
            FROM service_requests
            WHERE id = %s AND organization_id = %s
            FOR UPDATE
            """,
            (request_id, organization_id),
        ).fetchone()

        if not request:
            raise HTTPException(404, "Service request not found")

        # Verify service is ticketing category
        service = conn.execute(
            "SELECT category FROM services WHERE id = %s AND organization_id = %s",
            (request["service_id"], organization_id),
        ).fetchone()

        if not service or service["category"] != "ticketing":
            raise HTTPException(400, "Ticketing details only allowed for ticketing services")

        old_ticket_number = request.get("ticket_number") if hasattr(request, "get") else None

        updated = conn.execute(
            """
            UPDATE service_requests
            SET ticket_number = %s,
                buy_price = %s,
                sell_price = %s,
                invoice_ref = %s,
                updated_at = NOW()
            WHERE id = %s AND organization_id = %s
            RETURNING *
            """,
            (
                payload.ticket_number.strip(),
                payload.buy_price,
                payload.sell_price,
                payload.invoice_ref.strip() if payload.invoice_ref else None,
                request_id,
                organization_id,
            ),
        ).fetchone()

        write_request_audit(
            conn,
            user_id,
            organization_id,
            request_id,
            "service_request.ticketing_updated",
            {
                "ticket_number": payload.ticket_number,
                "buy_price": str(payload.buy_price),
                "sell_price": str(payload.sell_price),
                "commission": str(payload.sell_price - payload.buy_price),
                "invoice_ref": payload.invoice_ref,
            },
        )

        # Add computed commission
        result = dict(updated)
        result["commission"] = payload.sell_price - payload.buy_price

        return result


@router.post("/{request_id}/payments", status_code=status.HTTP_201_CREATED)
def create_service_request_payment(
    request_id: int,
    payload: ServiceRequestPaymentCreate,
    user: dict = Depends(require_permission("requests.manage_payments")),
):
    organization_id = user["organization_id"]
    user_id = user["id"]
    received_at = payload.received_at or "NOW()"

    with get_connection() as conn:
        request = conn.execute(
            "SELECT id, quoted_price FROM service_requests WHERE id = %s AND organization_id = %s",
            (request_id, organization_id),
        ).fetchone()

        if not request:
            raise HTTPException(404, "Service request not found")

        # Use parameterized query for received_at
        if payload.received_at:
            row = conn.execute(
                """
                INSERT INTO service_request_payments (
                    request_id, organization_id, amount, currency,
                    payment_type, payment_method, reference,
                    received_at, recorded_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    request_id,
                    organization_id,
                    payload.amount,
                    "ETB",
                    payload.payment_type.value,
                    payload.payment_method.value,
                    payload.reference,
                    payload.received_at,
                    user_id,
                ),
            ).fetchone()
        else:
            row = conn.execute(
                """
                INSERT INTO service_request_payments (
                    request_id, organization_id, amount, currency,
                    payment_type, payment_method, reference,
                    received_at, recorded_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, NOW(), %s)
                RETURNING *
                """,
                (
                    request_id,
                    organization_id,
                    payload.amount,
                    "ETB",
                    payload.payment_type.value,
                    payload.payment_method.value,
                    payload.reference,
                    user_id,
                ),
            ).fetchone()

        write_request_audit(
            conn,
            user_id,
            organization_id,
            request_id,
            "service_request.payment_recorded",
            {
                "amount": str(payload.amount),
                "payment_type": payload.payment_type.value,
                "payment_method": payload.payment_method.value,
                "reference": payload.reference,
            },
        )

        # Add recorder name
        result = dict(row)
        result["recorder_name"] = user.get("full_name")
        return result


@router.get("/{request_id}/payments")
def list_service_request_payments(
    request_id: int,
    user: dict = Depends(require_permission("requests.read")),
):
    organization_id = user["organization_id"]

    with get_connection() as conn:
        request = conn.execute(
            "SELECT id FROM service_requests WHERE id = %s AND organization_id = %s",
            (request_id, organization_id),
        ).fetchone()

        if not request:
            raise HTTPException(404, "Service request not found")

        payments = get_payments_for_request(conn, request_id, organization_id)
        return payments


@router.get("/{request_id}/financial-summary", response_model=ServiceRequestFinancialSummary)
def get_financial_summary(
    request_id: int,
    user: dict = Depends(require_permission("finance.view_request_link")),
):
    organization_id = user["organization_id"]

    with get_connection() as conn:
        request = conn.execute(
            "SELECT id, quoted_price, service_id FROM service_requests WHERE id = %s AND organization_id = %s",
            (request_id, organization_id),
        ).fetchone()

        if not request:
            raise HTTPException(404, "Service request not found")

        financials = compute_financials(conn, request_id, organization_id)
        service_category = get_service_category(conn, request["service_id"], organization_id)

        return ServiceRequestFinancialSummary(
            request_id=request_id,
            service_category=service_category,
            **financials,
        )


@router.get("/{request_id}/progress")
def get_service_request_progress(
    request_id: int,
    user: dict = Depends(require_permission("requests.read")),
):
    organization_id = user["organization_id"]

    with get_connection() as conn:
        request = conn.execute(
            """
            SELECT
                sr.*,
                creator.full_name AS creator_name,
                assignee.full_name AS assignee_name
            FROM service_requests sr
            LEFT JOIN users creator ON creator.id = sr.created_by
            LEFT JOIN users assignee ON assignee.id = sr.assigned_to
            WHERE sr.id = %s AND sr.organization_id = %s
            """,
            (request_id, organization_id),
        ).fetchone()

        if not request:
            raise HTTPException(404, "Service request not found")

        # Status history
        history = conn.execute(
            """
            SELECT
                h.*,
                u.full_name AS changed_by_name
            FROM request_status_history h
            LEFT JOIN users u ON u.id = h.changed_by
            WHERE h.request_id = %s AND h.organization_id = %s
            ORDER BY h.created_at ASC
            """,
            (request_id, organization_id),
        ).fetchall()

        # Payments
        payments = get_payments_for_request(conn, request_id, organization_id)

        # Requirements
        requirements = get_requirements_for_request(conn, request["service_id"], organization_id)

        # Financials
        financials = compute_financials(conn, request_id, organization_id)

        # Finance entries linked to this request
        income_entries = conn.execute(
            """
            SELECT id, amount, category, description, received_at, recorded_by
            FROM income_entries
            WHERE request_id = %s AND organization_id = %s
            ORDER BY received_at DESC
            """,
            (request_id, organization_id),
        ).fetchall()

        expense_entries = conn.execute(
            """
            SELECT id, amount, category, description, paid_at, recorded_by
            FROM expense_entries
            WHERE request_id = %s AND organization_id = %s
            ORDER BY paid_at DESC
            """,
            (request_id, organization_id),
        ).fetchall()

        # Build timeline
        timeline = []

        # 1. Requirements (from service)
        for req in requirements:
            timeline.append({
                "type": "requirement",
                "timestamp": request["created_at"],
                "title": f"Requirement: {req['title']}",
                "description": req["description"],
                "is_required": req["is_required"],
                "sort_order": req["sort_order"],
            })

        # 2. Request created with quoted price
        timeline.append({
            "type": "quote",
            "timestamp": request["created_at"],
            "title": "Quoted Price Set",
            "amount": str(financials["quoted_price"]),
            "currency": request["currency"],
            "notes": request["notes"] or None,
        })

        # 3. Ticketing details (if any)
        if request.get("ticket_number"):
            timeline.append({
                "type": "ticketing",
                "timestamp": request["updated_at"],
                "title": "Ticket Details Recorded",
                "ticket_number": request["ticket_number"],
                "from_city": request.get("from_city"),
                "to_city": request.get("to_city"),
                "buy_price": str(request["buy_price"]) if request.get("buy_price") else None,
                "sell_price": str(request["sell_price"]) if request.get("sell_price") else None,
                "commission": str(financials["commission"]) if financials["commission"] else None,
                "invoice_ref": request.get("invoice_ref"),
            })

        # 4. Status history
        for h in history:
            timeline.append({
                "type": "status_change",
                "timestamp": h["created_at"],
                "title": f"Status: {h['previous_status'] or 'created'} → {h['new_status']}",
                "changed_by": h["changed_by_name"],
                "note": h["note"] or None,
            })

        # 5. Payments
        for p in payments:
            timeline.append({
                "type": "payment",
                "timestamp": p["received_at"],
                "title": f"Payment: {p['payment_type'].title()}",
                "amount": str(p["amount"]),
                "currency": p["currency"],
                "method": p["payment_method"],
                "reference": p["reference"],
                "recorded_by": p.get("recorder_name"),
            })

        # 6. Finance entries
        for ie in income_entries:
            timeline.append({
                "type": "income_entry",
                "timestamp": ie["received_at"],
                "title": "Income Recorded (Auto-linked)",
                "amount": str(ie["amount"]),
                "category": ie["category"],
                "description": ie["description"],
            })

        for ee in expense_entries:
            timeline.append({
                "type": "expense_entry",
                "timestamp": ee["paid_at"],
                "title": "Expense Recorded (Auto-linked)",
                "amount": str(ee["amount"]),
                "category": ee["category"],
                "description": ee["description"],
            })

        # Sort timeline by timestamp
        timeline.sort(key=lambda x: x["timestamp"])

        return {
            "request": dict(request),
            "service_category": get_service_category(conn, request["service_id"], organization_id).value,
            "financials": financials,
            "requirements": requirements,
            "timeline": timeline,
        }


@router.get("")
def list_service_requests(
    request_status: str | None = Query(default=None, alias="status"),
    customer_phone: str | None = Query(default=None),
    assigned_to: int | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: dict = Depends(require_permission("requests.read")),
):
    organization_id = user["organization_id"]

    conditions = ["sr.organization_id = %s"]
    params = [organization_id]

    if request_status:
        if request_status not in ALLOWED_TRANSITIONS:
            raise HTTPException(422, "Invalid request status")
        conditions.append("sr.status = %s")
        params.append(request_status)

    if customer_phone:
        conditions.append("sr.tracking_id = %s")
        params.append(customer_phone.strip())

    if assigned_to is not None:
        conditions.append("sr.assigned_to = %s")
        params.append(assigned_to)

    params.extend([limit, offset])

    with get_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT
                sr.*,
                creator.full_name AS creator_name,
                assignee.full_name AS assignee_name
            FROM service_requests sr
            LEFT JOIN users creator ON creator.id = sr.created_by
            LEFT JOIN users assignee ON assignee.id = sr.assigned_to
            WHERE {" AND ".join(conditions)}
            ORDER BY sr.created_at DESC
            LIMIT %s OFFSET %s
            """,
            params,
        ).fetchall()

        # Add computed financials to each row
        results = []
        for row in rows:
            row_dict = dict(row)
            financials = compute_financials(conn, row["id"], organization_id)
            row_dict["total_paid"] = financials["total_paid"]
            row_dict["balance_due"] = financials["balance_due"]
            row_dict["commission"] = financials["commission"]
            results.append(row_dict)

        return results


@router.get("/{request_id}")
def get_service_request(
    request_id: int,
    user: dict = Depends(require_permission("requests.read")),
):
    organization_id = user["organization_id"]

    with get_connection() as conn:
        request = conn.execute(
            """
            SELECT
                sr.*,
                creator.full_name AS creator_name,
                assignee.full_name AS assignee_name
            FROM service_requests sr
            LEFT JOIN users creator ON creator.id = sr.created_by
            LEFT JOIN users assignee ON assignee.id = sr.assigned_to
            WHERE sr.id = %s AND sr.organization_id = %s
            """,
            (request_id, organization_id),
        ).fetchone()

        if not request:
            raise HTTPException(404, "Service request not found")

        history = conn.execute(
            """
            SELECT
                h.*,
                u.full_name AS changed_by_name
            FROM request_status_history h
            LEFT JOIN users u ON u.id = h.changed_by
            WHERE h.request_id = %s AND h.organization_id = %s
            ORDER BY h.created_at ASC
            """,
            (request_id, organization_id),
        ).fetchall()

        # Add computed fields
        result = dict(request)
        financials = compute_financials(conn, request_id, organization_id)
        result["total_paid"] = financials["total_paid"]
        result["balance_due"] = financials["balance_due"]
        result["commission"] = financials["commission"]
        result["service_category"] = get_service_category(conn, request["service_id"], organization_id).value
        result["requirements"] = get_requirements_for_request(conn, request["service_id"], organization_id)

        return {
            "request": result,
            "history": history,
        }


@router.patch("/{request_id}/status")
def update_service_request_status(
    request_id: int,
    payload: ServiceRequestStatusUpdate,
    user: dict = Depends(require_permission("requests.manage")),
):
    organization_id = user["organization_id"]
    user_id = user["id"]

    with get_connection() as conn:
        request = conn.execute(
            """
            SELECT id, status, service_id, sell_price, buy_price
            FROM service_requests
            WHERE id = %s AND organization_id = %s
            FOR UPDATE
            """,
            (request_id, organization_id),
        ).fetchone()

        if not request:
            raise HTTPException(404, "Service request not found")

        old_status = request["status"]
        new_status = payload.status

        if new_status not in ALLOWED_TRANSITIONS.get(old_status, set()):
            raise HTTPException(
                409,
                f"Cannot change status from {old_status} to {new_status}",
            )

        # If completing a ticketing request with sell_price set, auto-create income entry
        auto_income = False
        if new_status == "completed" and request.get("sell_price") and request.get("service_id"):
            service = conn.execute(
                "SELECT category FROM services WHERE id = %s AND organization_id = %s",
                (request["service_id"], organization_id),
            ).fetchone()
            if service and service["category"] == "ticketing":
                auto_income = True

        updated = conn.execute(
            """
            UPDATE service_requests
            SET status = %s,
                updated_at = NOW(),
                completed_at = CASE
                    WHEN %s = 'completed' THEN NOW()
                    ELSE completed_at
                END
            WHERE id = %s AND organization_id = %s
            RETURNING *
            """,
            (
                new_status,
                new_status,
                request_id,
                organization_id,
            ),
        ).fetchone()

        conn.execute(
            """
            INSERT INTO request_status_history (
                request_id,
                organization_id,
                previous_status,
                new_status,
                changed_by,
                note
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                request_id,
                organization_id,
                old_status,
                new_status,
                user_id,
                payload.note.strip(),
            ),
        )

        write_request_audit(
            conn,
            user_id,
            organization_id,
            request_id,
            "service_request.status_changed",
            {
                "previous_status": old_status,
                "new_status": new_status,
            },
        )

        # Auto-create income entry for completed ticketing
        if auto_income and updated["sell_price"]:
            commission = updated["sell_price"] - updated["buy_price"] if updated["buy_price"] else updated["sell_price"]
            from_city = updated.get("from_city") or "Unknown"
            to_city = updated.get("to_city") or "Unknown"
            ticket_num = updated.get("ticket_number") or "N/A"
            inv_ref = updated.get("invoice_ref") or "N/A"

            conn.execute(
                """
                INSERT INTO income_entries (
                    organization_id, amount, currency, category, description,
                    received_at, recorded_by, request_id
                )
                VALUES (%s, %s, 'ETB', %s, %s, NOW(), %s, %s)
                """,
                (
                    organization_id,
                    updated["sell_price"],
                    f"Ticketing: {from_city} → {to_city}",
                    f"Ticket #{ticket_num} | Invoice: {inv_ref} | Buy: {updated['buy_price']} | Commission: {commission}",
                    user_id,
                    request_id,
                ),
            )

            write_request_audit(
                conn,
                user_id,
                organization_id,
                request_id,
                "service_request.income_auto_created",
                {
                    "amount": str(updated["sell_price"]),
                    "category": f"Ticketing: {from_city} → {to_city}",
                    "commission": str(commission),
                },
            )

        # Add computed fields to response
        result = dict(updated)
        financials = compute_financials(conn, request_id, organization_id)
        result["total_paid"] = financials["total_paid"]
        result["balance_due"] = financials["balance_due"]
        result["commission"] = financials["commission"]
        result["service_category"] = get_service_category(conn, request["service_id"], organization_id).value

        return result


@router.get("/customer/{customer_id}")
def get_customer_requests(
    customer_id: int,
    user: dict = Depends(require_permission("requests.read")),
):
    organization_id = user["organization_id"]

    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT *
            FROM service_requests
            WHERE customer_id = %s AND organization_id = %s
            ORDER BY created_at DESC
            """,
            (customer_id, organization_id),
        ).fetchall()

        results = []
        for row in rows:
            row_dict = dict(row)
            financials = compute_financials(conn, row["id"], organization_id)
            row_dict["total_paid"] = financials["total_paid"]
            row_dict["balance_due"] = financials["balance_due"]
            row_dict["commission"] = financials["commission"]
            results.append(row_dict)

        return {
            "customer_id": customer_id,
            "total_requests": len(results),
            "requests": results,
        }