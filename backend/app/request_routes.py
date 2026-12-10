
import json

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database import get_connection
from app.dependencies import require_permission
from app.schemas import ServiceRequestCreate, ServiceRequestStatusUpdate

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
            SELECT id, name, price, currency
            FROM services
            WHERE id = %s
              AND organization_id = %s
              AND is_active = TRUE
            """,
            (payload.service_id, organization_id),
        ).fetchone()

        if not service:
            raise HTTPException(404, "Active service not found")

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
                status,
                notes,
                created_by,
                assigned_to
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, 'registered', %s, %s, %s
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
                service["price"],
                service["currency"],
                payload.notes.strip(),
                user_id,
                assigned_to,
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
            },
        )

        return dict(request)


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

        return rows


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
            WHERE sr.id = %s
              AND sr.organization_id = %s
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
            WHERE h.request_id = %s
              AND h.organization_id = %s
            ORDER BY h.created_at ASC
            """,
            (request_id, organization_id),
        ).fetchall()

        return {
            "request": dict(request),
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
            SELECT id, status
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

        return dict(updated)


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
            WHERE customer_id = %s
              AND organization_id = %s
            ORDER BY created_at DESC
            """,
            (customer_id, organization_id),
        ).fetchall()

        return {
            "customer_id": customer_id,
            "total_requests": len(rows),
            "requests": rows,
        }
