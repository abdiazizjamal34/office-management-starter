import json
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg.errors import UniqueViolation

from app.database import get_connection
from app.dependencies import current_user, require_permission
from app.schemas import (
    ServiceCategory,
    ServiceCreate,
    ServiceUpdate,
    ServiceRequirementCreate,
)

router = APIRouter(prefix="/api/services", tags=["Services"])

CURRENCY = "ETB"


def write_audit(
    conn,
    user: dict,
    action: str,
    entity_type: str,
    entity_id: int,
    details: dict | None = None,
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
        VALUES (%s, %s, %s, %s, %s, %s::jsonb)
        """,
        (
            user["organization_id"],
            user["id"],
            action,
            entity_type,
            str(entity_id),
            json.dumps(details or {}),
        ),
    )


def get_service_or_404(conn, service_id: int, organization_id: int):
    service = conn.execute(
        """
        SELECT id, organization_id, name, description, category,
               base_price, buy_price, sell_price, currency,
               estimated_days, is_active,
               created_at, updated_at
        FROM services
        WHERE id = %s AND organization_id = %s
        """,
        (service_id, organization_id),
    ).fetchone()

    if not service:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found",
        )

    return service


def get_requirements(conn, service_id: int, organization_id: int):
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


def service_response(conn, service, organization_id: int):
    result = dict(service)
    # Compute commission for ticketing services
    if result.get("buy_price") is not None and result.get("sell_price") is not None:
        result["commission"] = result["sell_price"] - result["buy_price"]
    else:
        result["commission"] = None
    result["requirements"] = get_requirements(
        conn,
        service["id"],
        organization_id,
    )
    return result


@router.get("")
def list_services(
    category: ServiceCategory | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    user: dict = Depends(require_permission("services.read")),
):
    organization_id = user["organization_id"]

    with get_connection() as conn:
        base_query = """
            SELECT id, name, description, category,
                   base_price, buy_price, sell_price, currency,
                   estimated_days, is_active, created_at, updated_at
            FROM services
            WHERE organization_id = %s
        """
        params = [organization_id]

        if category:
            base_query += " AND category = %s"
            params.append(category.value)

        if not include_inactive:
            base_query += " AND is_active = TRUE"

        base_query += " ORDER BY name ASC"

        rows = conn.execute(base_query, params).fetchall()

    return [dict(row) for row in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_service(
    payload: ServiceCreate,
    user: dict = Depends(require_permission("services.manage")),
):
    organization_id = user["organization_id"]

    try:
        with get_connection() as conn:
            row = conn.execute(
                """
                INSERT INTO services (
                    organization_id,
                    name,
                    description,
                    category,
                    base_price,
                    buy_price,
                    sell_price,
                    currency,
                    estimated_days,
                    created_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, name, description, category,
                          base_price, buy_price, sell_price, currency,
                          estimated_days, is_active, created_at, updated_at
                """,
                (
                    organization_id,
                    payload.name.strip(),
                    payload.description,
                    payload.category.value,
                    payload.base_price,
                    payload.buy_price,
                    payload.sell_price,
                    CURRENCY,
                    payload.estimated_days,
                    user["id"],
                ),
            ).fetchone()

            write_audit(
                conn,
                user,
                "service.created",
                "service",
                row["id"],
                {
                    "name": row["name"],
                    "category": row["category"],
                    "base_price": str(row["base_price"]),
                    "buy_price": str(row["buy_price"]) if row["buy_price"] else None,
                    "sell_price": str(row["sell_price"]) if row["sell_price"] else None,
                },
            )

            return service_response(conn, row, organization_id)

    except UniqueViolation:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A service with this name already exists",
        )


@router.get("/{service_id}")
def get_service(
    service_id: int,
    user: dict = Depends(require_permission("services.read")),
):
    with get_connection() as conn:
        service = get_service_or_404(
            conn,
            service_id,
            user["organization_id"],
        )
        return service_response(
            conn,
            service,
            user["organization_id"],
        )


@router.patch("/{service_id}")
def update_service(
    service_id: int,
    payload: ServiceUpdate,
    user: dict = Depends(require_permission("services.manage")),
):
    changes = payload.model_dump(exclude_unset=True)

    if not changes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No update fields were provided",
        )

    if any(
        value is None
        for field, value in changes.items()
        if field != "estimated_days"
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Update fields cannot be null",
        )

    # Only these fields can be updated through this endpoint.
    allowed_columns = {
        "name": "name",
        "description": "description",
        "category": "category",
        "base_price": "base_price",
        "buy_price": "buy_price",
        "sell_price": "sell_price",
        "estimated_days": "estimated_days",
        "is_active": "is_active",
    }

    if "name" in changes:
        changes["name"] = changes["name"].strip()

    if "category" in changes:
        changes["category"] = changes["category"].value

    assignments = []
    values = []

    for field, value in changes.items():
        column = allowed_columns.get(field)
        if not column:
            continue

        assignments.append(f"{column} = %s")
        values.append(value)

    assignments.append("updated_at = NOW()")

    organization_id = user["organization_id"]

    try:
        with get_connection() as conn:
            # Check if category is being changed and if requests exist
            if "category" in changes:
                existing = conn.execute(
                    "SELECT category FROM services WHERE id = %s AND organization_id = %s",
                    (service_id, organization_id),
                ).fetchone()
                if existing and existing["category"] != changes["category"]:
                    # Check for existing requests
                    req_count = conn.execute(
                        "SELECT COUNT(*) as cnt FROM service_requests WHERE service_id = %s AND organization_id = %s",
                        (service_id, organization_id),
                    ).fetchone()
                    if req_count and req_count["cnt"] > 0:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail="Cannot change category: service has existing requests",
                        )

            get_service_or_404(conn, service_id, organization_id)

            values.extend([service_id, organization_id])

            row = conn.execute(
                f"""
                UPDATE services
                SET {", ".join(assignments)}
                WHERE id = %s AND organization_id = %s
                RETURNING id, name, description, category,
                          base_price, buy_price, sell_price, currency,
                          estimated_days, is_active, created_at, updated_at
                """,
                values,
            ).fetchone()

            write_audit(
                conn,
                user,
                "service.updated",
                "service",
                service_id,
                {"updated_fields": list(changes.keys())},
            )

            return service_response(conn, row, organization_id)

    except UniqueViolation:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A service with this name already exists",
        )


@router.post(
    "/{service_id}/requirements",
    status_code=status.HTTP_201_CREATED,
)
def add_service_requirement(
    service_id: int,
    payload: ServiceRequirementCreate,
    user: dict = Depends(require_permission("services.manage")),
):
    organization_id = user["organization_id"]

    with get_connection() as conn:
        service = get_service_or_404(
            conn,
            service_id,
            organization_id,
        )

        if not service["is_active"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot add requirements to an inactive service",
            )

        row = conn.execute(
            """
            INSERT INTO service_requirements (
                service_id,
                organization_id,
                title,
                description,
                is_required,
                sort_order
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id, service_id, title, description,
                      is_required, sort_order, created_at
            """,
            (
                service_id,
                organization_id,
                payload.title.strip(),
                payload.description,
                payload.is_required,
                payload.sort_order,
            ),
        ).fetchone()

        write_audit(
            conn,
            user,
            "service.requirement.created",
            "service_requirement",
            row["id"],
            {
                "service_id": service_id,
                "title": row["title"],
            },
        )

        return dict(row)