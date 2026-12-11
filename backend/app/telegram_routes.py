
import hashlib
import hmac
import json
import logging
import secrets
from datetime import datetime, timezone
from urllib.parse import parse_qsl

import re
import httpx

from fastapi.params import Query
request_status: str | None = Query(default=None, alias="status")

from app.schemas import ServiceCreate

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Query,
    status,
)

from app.config import settings
from app.database import get_connection
from app.dependencies import current_user
from app.security import hash_password
from app.schemas import (
    TelegramLinkCodeOutput,
    TelegramLinkVerifyInput,
    TelegramLinkVerifyOutput,
    CustomerCreate,
    ServiceCreate,
    ServiceUpdate,
    ServiceRequestCreate,
    ServiceRequestStatusUpdate,
    ServiceRequestTicketingUpdate,
    ServiceRequestPaymentCreate,
    TelegramStaffCreate,
    StaffInvitationClaim,
    StaffTelegramUsernameUpdate,
    StaffOnboardingComplete,
)


from app.schemas import CustomerCreate

router = APIRouter(prefix="/api/telegram", tags=["Telegram"])
logger = logging.getLogger(__name__)


def hash_link_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


@router.post(
    "/link-code",
    response_model=TelegramLinkCodeOutput,
)
def create_link_code(user: dict = Depends(current_user)):
    # Generate a high-entropy, one-time code.
    code = secrets.token_hex(16).upper()
    code_hash = hash_link_code(code)

    with get_connection() as conn:
        # Revoke any previous unused codes for this user.
        conn.execute(
            """
            UPDATE telegram_link_codes
            SET revoked_at = NOW()
            WHERE user_id = %s
              AND used_at IS NULL
              AND revoked_at IS NULL
            """,
            (user["id"],),
        )

        conn.execute(
            """
            INSERT INTO telegram_link_codes
                (user_id, code_hash, expires_at)
            VALUES
                (%s, %s, NOW() + INTERVAL '10 minutes')
            """,
            (user["id"], code_hash),
        )

        conn.execute(
            """
            INSERT INTO audit_logs
                (organization_id, actor_user_id, action,
                 entity_type, entity_id, details)
            VALUES
                (%s, %s, 'telegram.link_code_created',
                 'user', %s, '{}'::jsonb)
            """,
            (
                user["organization_id"],
                user["id"],
                str(user["id"]),
            ),
        )

    # The plaintext code is returned only once.
    return {
        "code": code,
        "expires_in_seconds": 600,
    }


@router.post(
    "/verify-link",
    response_model=TelegramLinkVerifyOutput,
)
def verify_telegram_link(
    data: TelegramLinkVerifyInput,
    bot_secret: str = Header(
        default="",
        alias="X-Platform-Bot-Secret",
    ),
):
    expected_secret = settings.telegram_linking_secret

    if not expected_secret or not hmac.compare_digest(
        bot_secret,
        expected_secret,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid bot authentication",
        )

    code_hash = hash_link_code(data.code.upper())

    try:
        with get_connection() as conn:
            # Lock the code and its user to prevent simultaneous redemption.
            record = conn.execute(
                """
                SELECT
                    c.id AS code_id,
                    c.user_id,
                    c.expires_at,
                    c.used_at,
                    c.revoked_at,
                    c.attempt_count,
                    u.organization_id,
                    u.telegram_id,
                    u.is_active
                FROM telegram_link_codes c
                JOIN users u ON u.id = c.user_id
                WHERE c.code_hash = %s
                FOR UPDATE OF c, u
                """,
                (code_hash,),
            ).fetchone()

            if not record:
                raise HTTPException(
                    status_code=400,
                    detail="Invalid or expired linking code",
                )

            if (
                record["used_at"] is not None
                or record["revoked_at"] is not None
                or record["expires_at"] <= datetime.now(timezone.utc)
            ):
                raise HTTPException(
                    status_code=400,
                    detail="Invalid or expired linking code",
                )

            if not record["is_active"]:
                raise HTTPException(
                    status_code=403,
                    detail="Platform account is inactive",
                )

            existing_telegram_id = record["telegram_id"]

            if (
                existing_telegram_id is not None
                and existing_telegram_id != data.telegram_id
            ):
                raise HTTPException(
                    status_code=409,
                    detail="This platform account is already linked to another Telegram account",
                )

            # A Telegram account must not belong to another platform user.
            existing_owner = conn.execute(
                """
                SELECT id
                FROM users
                WHERE telegram_id = %s
                  AND id <> %s
                """,
                (data.telegram_id, record["user_id"]),
            ).fetchone()

            if existing_owner:
                raise HTTPException(
                    status_code=409,
                    detail="This Telegram account is already linked to another platform account",
                )

            conn.execute(
                """
                UPDATE users
                SET telegram_id = %s
                WHERE id = %s
                  AND organization_id = %s
                """,
                (
                    data.telegram_id,
                    record["user_id"],
                    record["organization_id"],
                ),
            )

            conn.execute(
                """
                UPDATE telegram_link_codes
                SET used_at = NOW()
                WHERE id = %s
                """,
                (record["code_id"],),
            )

            conn.execute(
                """
                INSERT INTO audit_logs
                    (organization_id, actor_user_id, action,
                     entity_type, entity_id, details)
                VALUES
                    (%s, %s, 'telegram.account_linked',
                     'user', %s, %s::jsonb)
                """,
                (
                    record["organization_id"],
                    record["user_id"],
                    str(record["user_id"]),
                    '{"source":"telegram_bot"}',
                ),
            )

    except Exception as exc:
        if getattr(exc, "sqlstate", None) == "23505":
            raise HTTPException(
                status_code=409,
                detail="This Telegram account is already linked",
            )
        raise

    return {
        "status": "linked",
        "message": "Telegram account linked successfully",
    }



@router.get("/me/{telegram_id}")
def get_telegram_user_profile(
    telegram_id: int,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    expected_secret = settings.telegram_linking_secret

    if not expected_secret or not hmac.compare_digest(
        bot_secret, expected_secret
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid bot authentication",
        )

    with get_connection() as conn:
        user = conn.execute(
            """
            SELECT
                u.id,
                u.full_name,
                u.email,
                u.role,
                u.organization_id,
                o.name AS organization_name
            FROM users u
            LEFT JOIN organizations o
                ON o.id = u.organization_id
            WHERE u.telegram_id = %s
              AND u.is_active = TRUE
            """,
            (telegram_id,),
        ).fetchone()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="Telegram account is not linked to an active platform account",
        )

    return {
        "id": user["id"],
        "full_name": user["full_name"],
        "email": user["email"],
        "role": user["role"],
        "organization_id": user["organization_id"],
        "organization_name": user["organization_name"],
    }



# ============================================================
# TELEGRAM BOT GATEWAY
# ============================================================

def authenticate_bot_request(bot_secret: str):
    expected_secret = settings.telegram_linking_secret

    if not expected_secret or not hmac.compare_digest(
        bot_secret,
        expected_secret,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid bot authentication",
        )


def get_linked_telegram_user(conn, telegram_id: int):
    user = conn.execute(
        """
        SELECT
            u.id,
            u.telegram_id,
            u.full_name,
            u.email,
            u.organization_id,
            u.is_active,
            o.name AS organization_name
        FROM users u
        LEFT JOIN organizations o
            ON o.id = u.organization_id
        WHERE u.telegram_id = %s
          AND u.is_active = TRUE
        """,
        (telegram_id,),
    ).fetchone()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Telegram account is not linked to an active platform account",
        )

    roles = conn.execute(
        """
        SELECT r.name
        FROM user_roles ur
        JOIN roles r ON r.id = ur.role_id
        WHERE ur.user_id = %s
          AND ur.organization_id = %s
        ORDER BY r.name
        """,
        (user["id"], user["organization_id"]),
    ).fetchall()

    permissions = conn.execute(
        """
        SELECT DISTINCT p.code
        FROM user_roles ur
        JOIN role_permissions rp ON rp.role_id = ur.role_id
        JOIN permissions p ON p.id = rp.permission_id
        WHERE ur.user_id = %s
          AND ur.organization_id = %s
        ORDER BY p.code
        """,
        (user["id"], user["organization_id"]),
    ).fetchall()

    user["roles"] = [row["name"] for row in roles]
    user["permissions"] = [row["code"] for row in permissions]

    return user


def require_bot_permission(user: dict, permission: str):
    if permission not in user["permissions"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Missing permission: {permission}",
        )


@router.get("/bot/{telegram_id}/context")
def get_bot_user_context(
    telegram_id: int,
    bot_secret: str = Header(
        default="",
        alias="X-Platform-Bot-Secret",
    ),
):
    authenticate_bot_request(bot_secret)

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)

    return {
        "id": user["id"],
        "telegram_id": user["telegram_id"],
        "full_name": user["full_name"],
        "email": user["email"],
        "organization_id": user["organization_id"],
        "organization_name": user["organization_name"],
        "roles": user["roles"],
        "permissions": user["permissions"],
    }


@router.get("/bot/{telegram_id}/services")
def get_bot_services(
    telegram_id: int,
    bot_secret: str = Header(
        default="",
        alias="X-Platform-Bot-Secret",
    ),
):
    authenticate_bot_request(bot_secret)

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)

        require_bot_permission(user, "services.read")

        services = conn.execute(
            """
            SELECT
                id,
                name,
                description,
                base_price,
                currency,
                estimated_days,
                is_active
            FROM services
            WHERE organization_id = %s
              AND is_active = TRUE
            ORDER BY name ASC
            """,
            (user["organization_id"],),
        ).fetchall()

    return [dict(service) for service in services]



# ============================================================
# TELEGRAM CUSTOMER OPERATIONS
# ============================================================

def normalize_bot_phone(phone: str) -> str:
    value = phone.strip()

    if value.startswith("+"):
        digits = re.sub(r"\D", "", value[1:])
    else:
        digits = re.sub(r"\D", "", value)

    # Ethiopian local mobile number
    if len(digits) == 10 and digits.startswith(("09", "07")):
        return "+251" + digits[1:]

    # Ethiopian international number
    if len(digits) == 12 and digits.startswith("251"):
        return "+" + digits

    # Other international E.164 numbers
    if value.startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits

    raise HTTPException(
        status_code=422,
        detail="Invalid phone number. Use an Ethiopian mobile number or international format.",
    )


@router.get("/bot/{telegram_id}/customers")
def bot_list_customers(
    telegram_id: int,
    search: str | None = None,
    limit: int = 20,
    bot_secret: str = Header(
        default="",
        alias="X-Platform-Bot-Secret",
    ),
):
    authenticate_bot_request(bot_secret)

    if limit < 1 or limit > 50:
        raise HTTPException(422, "Limit must be between 1 and 50")

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "customers.read")

        params = [user["organization_id"]]

        query = """
            SELECT id, full_name, phone, email, created_at
            FROM customers
            WHERE organization_id = %s
        """

        if search and search.strip():
            search_value = search.strip()

            try:
                phone = normalize_bot_phone(search_value)
            except HTTPException:
                phone = None

            if phone:
                query += " AND phone = %s"
                params.append(phone)
            else:
                query += " AND full_name ILIKE %s"
                params.append(f"%{search_value}%")

        query += " ORDER BY created_at DESC LIMIT %s"
        params.append(limit)

        rows = conn.execute(query, params).fetchall()

    return [dict(row) for row in rows]


@router.post(
    "/bot/{telegram_id}/customers",
    status_code=status.HTTP_201_CREATED,
)
def bot_create_customer(
    telegram_id: int,
    payload: CustomerCreate,
    bot_secret: str = Header(
        default="",
        alias="X-Platform-Bot-Secret",
    ),
):
    authenticate_bot_request(bot_secret)

    phone = normalize_bot_phone(payload.phone)

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "customers.manage")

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
                user["organization_id"],
                payload.full_name.strip(),
                phone,
                payload.email.strip() if payload.email else None,
            ),
        ).fetchone()

        if customer["was_created"]:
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
                VALUES (%s, %s, 'customer.created',
                        'customer', %s, %s::jsonb)
                """,
                (
                    user["organization_id"],
                    user["id"],
                    str(customer["id"]),
                    json.dumps({"source": "telegram_bot"}),
                ),
            )

        result = dict(customer)
        result.pop("was_created", None)
        result["existing_customer"] = not customer["was_created"]

    return result



# ============================================================
# TELEGRAM SERVICE REQUEST OPERATIONS
# ============================================================

BOT_ALLOWED_REQUEST_TRANSITIONS = {
    "registered": {"in_progress", "cancelled"},
    "in_progress": {"ready", "cancelled"},
    "ready": {"in_progress", "completed", "cancelled"},
    "completed": set(),
    "cancelled": set(),
}


def write_bot_request_audit(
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


# ------------------------------------------------------------
# LIST SERVICE REQUESTS
# GET /api/telegram/bot/{telegram_id}/service-requests
# ------------------------------------------------------------

@router.get("/bot/{telegram_id}/service-requests")
def bot_list_service_requests(
    telegram_id: int,
    request_status: str | None = Query(default=None, alias="status"),
    customer_phone: str | None = None,
    assigned_to: int | None = None,
    limit: int = Query(default=20, ge=1, le=50),
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)

    conditions = ["sr.organization_id = %s"]
    params = []

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "requests.read")

        params.append(user["organization_id"])

        if request_status:
            if request_status not in BOT_ALLOWED_REQUEST_TRANSITIONS:
                raise HTTPException(422, "Invalid request status")

            conditions.append("sr.status = %s")
            params.append(request_status)

        if customer_phone:
            conditions.append("sr.tracking_id = %s")
            params.append(customer_phone.strip())

        if assigned_to is not None:
            conditions.append("sr.assigned_to = %s")
            params.append(assigned_to)

        params.append(limit)

        rows = conn.execute(
            f"""
            SELECT
                sr.*,
                creator.full_name AS creator_name,
                assignee.full_name AS assignee_name
            FROM service_requests sr
            LEFT JOIN users creator
                ON creator.id = sr.created_by
            LEFT JOIN users assignee
                ON assignee.id = sr.assigned_to
            WHERE {" AND ".join(conditions)}
            ORDER BY sr.created_at DESC
            LIMIT %s
            """,
            params,
        ).fetchall()

        return [dict(row) for row in rows]


# ------------------------------------------------------------
# CREATE SERVICE REQUEST
# POST /api/telegram/bot/{telegram_id}/service-requests
# ------------------------------------------------------------

@router.post(
    "/bot/{telegram_id}/service-requests",
    status_code=status.HTTP_201_CREATED,
)
def bot_create_service_request(
    telegram_id: int,
    payload: ServiceRequestCreate,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "requests.manage")

        organization_id = user["organization_id"]
        user_id = user["id"]

        customer = conn.execute(
            """
            SELECT id, full_name, phone
            FROM customers
            WHERE id = %s
              AND organization_id = %s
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

        # Validate ticketing prices if service is ticketing
        service_category = service["category"]
        if service_category == "ticketing":
            if payload.buy_price is None or payload.sell_price is None:
                raise HTTPException(
                    422,
                    "Ticketing services require buy_price and sell_price",
                )
            if payload.sell_price < payload.buy_price:
                raise HTTPException(
                    422,
                    "sell_price must be >= buy_price",
                )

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
                assigned_to,
                from_city,
                to_city,
                buy_price,
                sell_price
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, 'registered', %s, %s, %s,
                %s, %s, %s, %s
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
                payload.notes.strip(),
                user_id,
                assigned_to,
                payload.from_city,
                payload.to_city,
                payload.buy_price,
                payload.sell_price,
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
                "Request registered through Telegram",
            ),
        )

        write_bot_request_audit(
            conn,
            user_id,
            organization_id,
            request["id"],
            "service_request.created",
            {
                "customer_id": customer["id"],
                "service_id": service["id"],
                "assigned_to": assigned_to,
                "source": "telegram_bot",
            },
        )

        return dict(request)


# ------------------------------------------------------------
# GET SERVICE REQUEST DETAILS AND HISTORY
# GET /api/telegram/bot/{telegram_id}/service-requests/{request_id}
# ------------------------------------------------------------

@router.get("/bot/{telegram_id}/service-requests/{request_id}")
def bot_get_service_request(
    telegram_id: int,
    request_id: int,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "requests.read")

        organization_id = user["organization_id"]

        request = conn.execute(
            """
            SELECT
                sr.*,
                creator.full_name AS creator_name,
                assignee.full_name AS assignee_name
            FROM service_requests sr
            LEFT JOIN users creator
                ON creator.id = sr.created_by
            LEFT JOIN users assignee
                ON assignee.id = sr.assigned_to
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
            "history": [dict(row) for row in history],
        }


# ------------------------------------------------------------
# UPDATE REQUEST STATUS
# PATCH /api/telegram/bot/{telegram_id}/service-requests/{request_id}/status
# ------------------------------------------------------------

@router.patch(
    "/bot/{telegram_id}/service-requests/{request_id}/status"
)
def bot_update_service_request_status(
    telegram_id: int,
    request_id: int,
    payload: ServiceRequestStatusUpdate,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "requests.manage")

        organization_id = user["organization_id"]
        user_id = user["id"]

        request = conn.execute(
            """
            SELECT id, status
            FROM service_requests
            WHERE id = %s
              AND organization_id = %s
            FOR UPDATE
            """,
            (request_id, organization_id),
        ).fetchone()

        if not request:
            raise HTTPException(404, "Service request not found")

        old_status = request["status"]
        new_status = payload.status

        if new_status not in BOT_ALLOWED_REQUEST_TRANSITIONS.get(
            old_status, set()
        ):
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
            WHERE id = %s
              AND organization_id = %s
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

        write_bot_request_audit(
            conn,
            user_id,
            organization_id,
            request_id,
            "service_request.status_changed",
            {
                "previous_status": old_status,
                "new_status": new_status,
                "source": "telegram_bot",
            },
        )

        return dict(updated)



from psycopg.errors import UniqueViolation


@router.post(
    "/bot/{telegram_id}/services",
    status_code=status.HTTP_201_CREATED,
)
def bot_create_service(
    telegram_id: int,
    payload: ServiceCreate,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)

    try:
        with get_connection() as conn:
            user = get_linked_telegram_user(conn, telegram_id)
            require_bot_permission(user, "services.manage")

            row = conn.execute(
                """
                INSERT INTO services (
                    organization_id,
                    name,
                    description,
                    base_price,
                    currency,
                    estimated_days,
                    created_by
                )
                VALUES (%s, %s, %s, %s, 'ETB', %s, %s)
                RETURNING
                    id,
                    name,
                    description,
                    base_price,
                    currency,
                    estimated_days,
                    is_active,
                    created_at,
                    updated_at
                """,
                (
                    user["organization_id"],
                    payload.name.strip(),
                    payload.description or "",
                    payload.base_price,
                    payload.estimated_days,
                    user["id"],
                ),
            ).fetchone()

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
                VALUES (%s, %s, 'service.created', 'service', %s, %s::jsonb)
                """,
                (
                    user["organization_id"],
                    user["id"],
                    str(row["id"]),
                    json.dumps({
                        "name": row["name"],
                        "base_price": str(row["base_price"]),
                        "source": "telegram_bot",
                    }),
                ),
            )

            return dict(row)

    except UniqueViolation:
        raise HTTPException(
            status_code=409,
            detail="A service with this name already exists",
        )


# ============================================================
# ADMIN STAFF MANAGEMENT AND STAFF ONBOARDING
# ============================================================

@router.get("/bot/{telegram_id}/departments")
def bot_list_departments(
    telegram_id: int,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)
    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "departments.read")
        rows = conn.execute(
            """
            SELECT id, name
            FROM departments
            WHERE organization_id = %s AND is_active = TRUE
            ORDER BY name
            """,
            (user["organization_id"],),
        ).fetchall()
    return [dict(row) for row in rows]


@router.get("/bot/{telegram_id}/staff")
def bot_list_staff(
    telegram_id: int,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)
    with get_connection() as conn:
        admin = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(admin, "users.read")
        rows = conn.execute(
            """
            SELECT
                u.id,
                u.full_name,
                u.email,
                u.is_active,
                u.created_at,
                (
                    SELECT si.expected_telegram_username
                    FROM staff_invitations si
                    WHERE si.user_id = u.id
                      AND si.organization_id = u.organization_id
                      AND si.revoked_at IS NULL
                      AND si.completed_at IS NULL
                    ORDER BY si.created_at DESC
                    LIMIT 1
                ) AS expected_telegram_username,
                EXISTS (
                    SELECT 1
                    FROM staff_invitations pending_invite
                    WHERE pending_invite.user_id = u.id
                      AND pending_invite.organization_id = u.organization_id
                      AND pending_invite.revoked_at IS NULL
                      AND pending_invite.completed_at IS NULL
                      AND pending_invite.claimed_telegram_id IS NULL
                ) AS invitation_editable,
                e.employee_number,
                e.job_title,
                e.phone,
                d.name AS department_name,
                ARRAY_AGG(DISTINCT r.name ORDER BY r.name)
                    FILTER (WHERE r.name IS NOT NULL) AS roles
            FROM users u
            JOIN employees e
                ON e.user_id = u.id
               AND e.organization_id = u.organization_id
            LEFT JOIN departments d
                ON d.id = e.department_id
               AND d.organization_id = u.organization_id
            LEFT JOIN user_roles ur
                ON ur.user_id = u.id
               AND ur.organization_id = u.organization_id
            LEFT JOIN roles r ON r.id = ur.role_id
            WHERE u.organization_id = %s
            GROUP BY u.id, e.id, d.name
            ORDER BY u.created_at DESC
            LIMIT 50
            """,
            (admin["organization_id"],),
        ).fetchall()
    return [dict(row) for row in rows]


@router.patch("/bot/{telegram_id}/staff/{staff_user_id}/telegram-username")
def bot_update_staff_telegram_username(
    telegram_id: int,
    staff_user_id: int,
    payload: StaffTelegramUsernameUpdate,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)
    username = payload.telegram_username.strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", username):
        raise HTTPException(
            422,
            "Enter a Telegram username with 5–32 letters, numbers, or underscores, starting with a letter",
        )

    with get_connection() as conn:
        admin = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(admin, "users.manage")

        invitation = conn.execute(
            """
            SELECT si.id, si.expected_telegram_username
            FROM staff_invitations si
            JOIN users target ON target.id = si.user_id
            WHERE si.user_id = %s
              AND si.organization_id = %s
              AND target.organization_id = %s
              AND target.is_active = FALSE
              AND si.revoked_at IS NULL
              AND si.completed_at IS NULL
              AND si.claimed_telegram_id IS NULL
            ORDER BY si.created_at DESC
            LIMIT 1
            FOR UPDATE OF si
            """,
            (staff_user_id, admin["organization_id"], admin["organization_id"]),
        ).fetchone()
        if not invitation:
            raise HTTPException(
                404,
                "No unclaimed staff invitation is available to edit for this account",
            )

        conn.execute(
            """
            UPDATE staff_invitations
            SET expected_telegram_username = %s,
                expires_at = NOW() + INTERVAL '72 hours'
            WHERE id = %s
            """,
            (username, invitation["id"]),
        )
        conn.execute(
            """
            INSERT INTO audit_logs (
                organization_id, actor_user_id, action,
                entity_type, entity_id, details
            )
            VALUES (%s, %s, 'staff.invitation_username_updated', 'user', %s, %s::jsonb)
            """,
            (
                admin["organization_id"],
                admin["id"],
                str(staff_user_id),
                json.dumps({"source": "telegram_bot", "telegram_username": username}),
            ),
        )

    return {
        "status": "updated",
        "telegram_username": username,
        "expires_in_hours": 72,
    }


@router.post("/bot/{telegram_id}/staff", status_code=status.HTTP_201_CREATED)
def bot_create_staff(
    telegram_id: int,
    payload: TelegramStaffCreate,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)
    phone = normalize_bot_phone(payload.phone) if payload.phone else None
    expected_username = (
        payload.telegram_username.strip().lstrip("@")
        if payload.telegram_username else None
    )
    if expected_username and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", expected_username):
        raise HTTPException(
            422,
            "Enter a Telegram username with 5–32 letters, numbers, or underscores, starting with a letter",
        )
    email = payload.email.strip().lower()
    invitation_token = secrets.token_hex(16).upper()
    token_hash = hash_link_code(invitation_token)

    try:
        with get_connection() as conn:
            admin = get_linked_telegram_user(conn, telegram_id)
            require_bot_permission(admin, "users.manage")
            organization_id = admin["organization_id"]

            if payload.role_name == "department_manager" and payload.department_id is None:
                raise HTTPException(422, "A department is required for a department manager")

            role = conn.execute(
                "SELECT id FROM roles WHERE name = %s",
                (payload.role_name,),
            ).fetchone()
            if not role:
                raise HTTPException(422, "Selected staff role is unavailable")

            if payload.department_id is not None:
                department = conn.execute(
                    """
                    SELECT id FROM departments
                    WHERE id = %s AND organization_id = %s AND is_active = TRUE
                    """,
                    (payload.department_id, organization_id),
                ).fetchone()
                if not department:
                    raise HTTPException(404, "Department not found in this company")

            user = conn.execute(
                """
                INSERT INTO users (
                    full_name, email, password_hash, role, is_active, organization_id
                )
                VALUES (%s, %s, NULL, 'staff', FALSE, %s)
                RETURNING id, full_name, email
                """,
                (payload.full_name.strip(), email, organization_id),
            ).fetchone()

            conn.execute(
                """
                INSERT INTO user_roles (user_id, role_id, organization_id)
                VALUES (%s, %s, %s)
                """,
                (user["id"], role["id"], organization_id),
            )

            conn.execute(
                """
                INSERT INTO employees (
                    organization_id, user_id, department_id, employee_number,
                    job_title, phone
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    organization_id,
                    user["id"],
                    payload.department_id,
                    payload.employee_number.strip(),
                    payload.job_title.strip(),
                    phone,
                ),
            )

            conn.execute(
                """
                INSERT INTO staff_invitations (
                    user_id, organization_id, token_hash,
                    expected_telegram_username, expires_at, created_by
                )
                VALUES (%s, %s, %s, %s, NOW() + INTERVAL '72 hours', %s)
                """,
                (
                    user["id"],
                    organization_id,
                    token_hash,
                    expected_username,
                    admin["id"],
                ),
            )

            conn.execute(
                """
                INSERT INTO audit_logs (
                    organization_id, actor_user_id, action,
                    entity_type, entity_id, details
                )
                VALUES (%s, %s, 'staff.invited', 'user', %s, %s::jsonb)
                """,
                (
                    organization_id,
                    admin["id"],
                    str(user["id"]),
                    json.dumps({"role": payload.role_name, "source": "telegram_bot"}),
                ),
            )

            return {
                "user_id": user["id"],
                "full_name": user["full_name"],
                "email": user["email"],
                "invite_token": invitation_token,
                "expires_in_hours": 72,
            }
    except UniqueViolation:
        raise HTTPException(
            status_code=409,
            detail="Email or employee number already exists in this company",
        )


@router.post("/staff-invitations/claim")
def claim_staff_invitation(
    payload: StaffInvitationClaim,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)
    token_hash = hash_link_code(payload.token.upper())

    with get_connection() as conn:
        invitation = conn.execute(
            """
            SELECT si.*, u.full_name, u.email, u.telegram_id, u.is_active
            FROM staff_invitations si
            JOIN users u ON u.id = si.user_id
            WHERE si.token_hash = %s
            FOR UPDATE OF si, u
            """,
            (token_hash,),
        ).fetchone()

        if not invitation or invitation["revoked_at"] is not None:
            raise HTTPException(400, "This staff invitation is invalid or expired")
        if invitation["expires_at"] <= datetime.now(timezone.utc):
            raise HTTPException(400, "This staff invitation is invalid or expired")
        if invitation["completed_at"] is not None:
            raise HTTPException(409, "Staff account setup is already complete")
        if invitation["is_active"]:
            raise HTTPException(409, "This staff account is already active")

        actual_username = (
            payload.telegram_username.strip().lstrip("@")
            if payload.telegram_username else None
        )

        if invitation["claimed_telegram_id"] is not None:
            if invitation["claimed_telegram_id"] != payload.telegram_id:
                raise HTTPException(409, "This invitation was already claimed")
        else:
            expected_username = invitation["expected_telegram_username"]
            if not expected_username:
                raise HTTPException(
                    409,
                    "The administrator must add the staff member's Telegram username before this invitation can be claimed",
                )
            if not actual_username or actual_username.casefold() != expected_username.casefold():
                raise HTTPException(
                    403,
                    "The Telegram username does not match this staff invitation. Ask the administrator to correct it.",
                )
            if (
                invitation["telegram_id"] is not None
                and invitation["telegram_id"] != payload.telegram_id
            ):
                raise HTTPException(409, "This Telegram account is linked elsewhere")

            try:
                conn.execute(
                    """
                    UPDATE users
                    SET telegram_id = %s, telegram_username = %s
                    WHERE id = %s
                    """,
                    (
                        payload.telegram_id,
                        actual_username,
                        invitation["user_id"],
                    ),
                )
            except UniqueViolation:
                raise HTTPException(409, "This Telegram account is already linked")

            conn.execute(
                """
                UPDATE staff_invitations
                SET claimed_telegram_id = %s, claimed_at = NOW()
                WHERE id = %s
                """,
                (payload.telegram_id, invitation["id"]),
            )

            conn.execute(
                """
                INSERT INTO audit_logs (
                    organization_id, actor_user_id, action,
                    entity_type, entity_id, details
                )
                VALUES (%s, NULL, 'staff.invitation_claimed', 'user', %s, %s::jsonb)
                """,
                (
                    invitation["organization_id"],
                    str(invitation["user_id"]),
                    json.dumps({"source": "telegram_bot"}),
                ),
            )

    return {
        "status": "claimed",
        "full_name": invitation["full_name"],
        "email": invitation["email"],
        "setup_token": payload.token.upper(),
    }


def validate_telegram_mini_app_init_data(init_data: str) -> int:
    bot_token = settings.telegram_bot_token
    if not bot_token:
        raise HTTPException(503, "Telegram Mini App validation is not configured")

    fields = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = fields.pop("hash", None)
    if not received_hash:
        raise HTTPException(401, "Telegram identity could not be verified")

    data_check_string = "\n".join(
        f"{key}={value}" for key, value in sorted(fields.items())
    )
    secret_key = hmac.new(
        b"WebAppData",
        bot_token.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    expected_hash = hmac.new(
        secret_key,
        data_check_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(received_hash, expected_hash):
        raise HTTPException(401, "Telegram identity could not be verified")

    try:
        auth_date = int(fields["auth_date"])
        user_data = json.loads(fields["user"])
        telegram_id = int(user_data["id"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise HTTPException(401, "Telegram identity data is incomplete")

    now = int(datetime.now(timezone.utc).timestamp())
    if auth_date > now + 30 or now - auth_date > 600:
        raise HTTPException(401, "Telegram session has expired. Reopen the setup screen.")
    return telegram_id


@router.post("/staff-onboarding/complete")
async def complete_staff_onboarding(payload: StaffOnboardingComplete):
    telegram_id = validate_telegram_mini_app_init_data(payload.init_data)
    token_hash = hash_link_code(payload.invite_token.upper())
    password_digest = hash_password(payload.password)

    with get_connection() as conn:
        invitation = conn.execute(
            """
            SELECT si.*, u.organization_id AS user_organization_id, u.is_active
            FROM staff_invitations si
            JOIN users u ON u.id = si.user_id
            WHERE si.token_hash = %s
            FOR UPDATE OF si, u
            """,
            (token_hash,),
        ).fetchone()
        if (
            not invitation
            or invitation["revoked_at"] is not None
            or invitation["expires_at"] <= datetime.now(timezone.utc)
            or invitation["completed_at"] is not None
            or invitation["claimed_telegram_id"] != telegram_id
            or invitation["is_active"]
        ):
            raise HTTPException(400, "This setup invitation is invalid or expired")

        conn.execute(
            """
            UPDATE users
            SET password_hash = %s, is_active = TRUE
            WHERE id = %s AND organization_id = %s
            """,
            (
                password_digest,
                invitation["user_id"],
                invitation["user_organization_id"],
            ),
        )
        conn.execute(
            "UPDATE staff_invitations SET completed_at = NOW() WHERE id = %s",
            (invitation["id"],),
        )
        conn.execute(
            """
            INSERT INTO audit_logs (
                organization_id, actor_user_id, action,
                entity_type, entity_id, details
            )
            VALUES (%s, %s, 'staff.onboarding_completed', 'user', %s, %s::jsonb)
            """,
            (
                invitation["organization_id"],
                invitation["user_id"],
                str(invitation["user_id"]),
                json.dumps({"source": "telegram_mini_app"}),
            ),
        )

    bot_token = settings.telegram_bot_token
    if bot_token:
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                response = await client.post(
                    f"https://api.telegram.org/bot{bot_token}/sendMessage",
                    json={
                        "chat_id": telegram_id,
                        "text": (
                            "Welcome to the team! Your staff account is active.\n\n"
                            "Open the menu below to get started, or use /start."
                        ),
                    },
                )
            if response.is_error:
                logger.warning(
                    "Staff activation notice was not delivered (HTTP %s)",
                    response.status_code,
                )
        except Exception as exc:
            # Do not log the exception: Telegram request URLs include the bot token.
            logger.warning(
                "Staff activation notice could not be delivered (%s)",
                type(exc).__name__,
            )

    return {"status": "active", "message": "Staff profile setup is complete"}


@router.patch("/bot/{telegram_id}/services/{service_id}")
def bot_update_service(
    telegram_id: int,
    service_id: int,
    payload: ServiceUpdate,
    bot_secret: str = Header(
        default="",
        alias="X-Platform-Bot-Secret",
    ),
):
    authenticate_bot_request(bot_secret)

    changes = payload.model_dump(exclude_unset=True)

    if not changes:
        raise HTTPException(
            status_code=400,
            detail="No update fields were provided",
        )

    # Match the existing platform service update rules.
    if any(
        value is None
        for field, value in changes.items()
        if field != "estimated_days"
    ):
        raise HTTPException(
            status_code=422,
            detail="Update fields cannot be null",
        )

    allowed_columns = {
        "name": "name",
        "description": "description",
        "base_price": "base_price",
        "estimated_days": "estimated_days",
        "is_active": "is_active",
    }

    if "name" in changes:
        changes["name"] = changes["name"].strip()

    assignments = []
    values = []

    for field, value in changes.items():
        column = allowed_columns.get(field)

        if not column:
            continue

        assignments.append(f"{column} = %s")
        values.append(value)

    assignments.append("updated_at = NOW()")

    try:
        with get_connection() as conn:
            user = get_linked_telegram_user(conn, telegram_id)
            require_bot_permission(user, "services.manage")

            organization_id = user["organization_id"]

            service = conn.execute(
                """
                SELECT id
                FROM services
                WHERE id = %s
                  AND organization_id = %s
                """,
                (service_id, organization_id),
            ).fetchone()

            if not service:
                raise HTTPException(
                    status_code=404,
                    detail="Service not found",
                )

            values.extend([service_id, organization_id])

            row = conn.execute(
                f"""
                UPDATE services
                SET {", ".join(assignments)}
                WHERE id = %s
                  AND organization_id = %s
                RETURNING
                    id,
                    name,
                    description,
                    base_price,
                    currency,
                    estimated_days,
                    is_active,
                    created_at,
                    updated_at
                """,
                values,
            ).fetchone()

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
                VALUES (
                    %s, %s, 'service.updated',
                    'service', %s, %s::jsonb
                )
                """,
                (
                    organization_id,
                    user["id"],
                    str(service_id),
                    json.dumps({
                        "updated_fields": list(changes.keys()),
                        "source": "telegram_bot",
                    }),
                ),
            )

            return dict(row)

    except UniqueViolation:
        raise HTTPException(
            status_code=409,
            detail="A service with this name already exists",
        )


# ============================================================
# BOT TICKETING & PAYMENTS ENDPOINTS
# ============================================================

@router.patch(
    "/bot/{telegram_id}/service-requests/{request_id}/ticketing",
)
def bot_update_service_request_ticketing(
    telegram_id: int,
    request_id: int,
    payload: ServiceRequestTicketingUpdate,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "requests.manage_ticketing")

        organization_id = user["organization_id"]
        user_id = user["id"]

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

        conn.execute(
            """
            INSERT INTO audit_logs (
                organization_id, actor_user_id, action,
                entity_type, entity_id, details
            )
            VALUES (%s, %s, 'service_request.ticketing_updated', 'service_request', %s, %s::jsonb)
            """,
            (
                organization_id,
                user_id,
                str(request_id),
                json.dumps({
                    "source": "telegram_bot",
                    "ticket_number": payload.ticket_number,
                    "buy_price": str(payload.buy_price),
                    "sell_price": str(payload.sell_price),
                    "commission": str(payload.sell_price - payload.buy_price),
                    "invoice_ref": payload.invoice_ref,
                }),
            ),
        )

        result = dict(updated)
        result["commission"] = payload.sell_price - payload.buy_price
        return result


@router.post(
    "/bot/{telegram_id}/service-requests/{request_id}/payments",
    status_code=status.HTTP_201_CREATED,
)
def bot_create_service_request_payment(
    telegram_id: int,
    request_id: int,
    payload: ServiceRequestPaymentCreate,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "requests.manage_payments")

        organization_id = user["organization_id"]
        user_id = user["id"]

        request = conn.execute(
            "SELECT id, quoted_price FROM service_requests WHERE id = %s AND organization_id = %s",
            (request_id, organization_id),
        ).fetchone()

        if not request:
            raise HTTPException(404, "Service request not found")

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

        conn.execute(
            """
            INSERT INTO audit_logs (
                organization_id, actor_user_id, action,
                entity_type, entity_id, details
            )
            VALUES (%s, %s, 'service_request.payment_recorded', 'service_request', %s, %s::jsonb)
            """,
            (
                organization_id,
                user_id,
                str(request_id),
                json.dumps({
                    "source": "telegram_bot",
                    "amount": str(payload.amount),
                    "payment_type": payload.payment_type.value,
                    "payment_method": payload.payment_method.value,
                    "reference": payload.reference,
                }),
            ),
        )

        result = dict(row)
        result["recorder_name"] = user.get("full_name")
        return result


@router.get("/bot/{telegram_id}/service-requests/{request_id}/payments")
def bot_list_service_request_payments(
    telegram_id: int,
    request_id: int,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "requests.read")

        organization_id = user["organization_id"]

        request = conn.execute(
            "SELECT id FROM service_requests WHERE id = %s AND organization_id = %s",
            (request_id, organization_id),
        ).fetchone()

        if not request:
            raise HTTPException(404, "Service request not found")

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


@router.get("/bot/{telegram_id}/service-requests/{request_id}/financial-summary")
def bot_get_financial_summary(
    telegram_id: int,
    request_id: int,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "requests.read")

        organization_id = user["organization_id"]

        request = conn.execute(
            "SELECT id, quoted_price, service_id FROM service_requests WHERE id = %s AND organization_id = %s",
            (request_id, organization_id),
        ).fetchone()

        if not request:
            raise HTTPException(404, "Service request not found")

        # Compute financials
        paid_row = conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0) as total
            FROM service_request_payments
            WHERE request_id = %s AND organization_id = %s AND payment_type != 'refund'
            """,
            (request_id, organization_id),
        ).fetchone()
        total_paid = paid_row["total"] if paid_row else Decimal("0")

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
        quoted_price = request["quoted_price"]
        balance_due = quoted_price - net_paid

        # Commission (if ticketing)
        commission = None
        buy_price = None
        sell_price = None
        ticketing = conn.execute(
            "SELECT buy_price, sell_price FROM service_requests WHERE id = %s",
            (request_id,),
        ).fetchone()
        if ticketing and ticketing["buy_price"] is not None and ticketing["sell_price"] is not None:
            buy_price = ticketing["buy_price"]
            sell_price = ticketing["sell_price"]
            commission = sell_price - buy_price

        # Service category
        service = conn.execute(
            "SELECT category FROM services WHERE id = %s AND organization_id = %s",
            (request["service_id"], organization_id),
        ).fetchone()
        service_category = service["category"] if service else "facilitation"

        return {
            "request_id": request_id,
            "quoted_price": quoted_price,
            "total_paid": net_paid,
            "balance_due": balance_due,
            "service_category": service_category,
            "buy_price": buy_price,
            "sell_price": sell_price,
            "commission": commission,
        }


@router.get("/bot/{telegram_id}/service-requests/{request_id}/progress")
def bot_get_service_request_progress(
    telegram_id: int,
    request_id: int,
    bot_secret: str = Header(default="", alias="X-Platform-Bot-Secret"),
):
    authenticate_bot_request(bot_secret)

    with get_connection() as conn:
        user = get_linked_telegram_user(conn, telegram_id)
        require_bot_permission(user, "requests.read")

        organization_id = user["organization_id"]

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
        payments = conn.execute(
            """
            SELECT p.*, u.full_name as recorder_name
            FROM service_request_payments p
            LEFT JOIN users u ON u.id = p.recorded_by
            WHERE p.request_id = %s AND p.organization_id = %s
            ORDER BY p.received_at DESC
            """,
            (request_id, organization_id),
        ).fetchall()

        # Requirements
        requirements = conn.execute(
            """
            SELECT id, service_id, title, description,
                   is_required, sort_order, created_at
            FROM service_requirements
            WHERE service_id = %s AND organization_id = %s
            ORDER BY sort_order ASC, id ASC
            """,
            (request["service_id"], organization_id),
        ).fetchall()

        # Financials
        paid_row = conn.execute(
            """
            SELECT COALESCE(SUM(amount), 0) as total
            FROM service_request_payments
            WHERE request_id = %s AND organization_id = %s AND payment_type != 'refund'
            """,
            (request_id, organization_id),
        ).fetchone()
        total_paid = paid_row["total"] if paid_row else Decimal("0")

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
        quoted_price = request["quoted_price"]
        balance_due = quoted_price - net_paid

        commission = None
        buy_price = None
        sell_price = None
        ticketing = conn.execute(
            "SELECT buy_price, sell_price FROM service_requests WHERE id = %s",
            (request_id,),
        ).fetchone()
        if ticketing and ticketing["buy_price"] is not None and ticketing["sell_price"] is not None:
            buy_price = ticketing["buy_price"]
            sell_price = ticketing["sell_price"]
            commission = sell_price - buy_price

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
            "amount": str(quoted_price),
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
                "commission": str(commission) if commission else None,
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

        # Service category
        service = conn.execute(
            "SELECT category FROM services WHERE id = %s AND organization_id = %s",
            (request["service_id"], organization_id),
        ).fetchone()
        service_category = service["category"] if service else "facilitation"

        return {
            "request": dict(request),
            "service_category": service_category,
            "financials": {
                "quoted_price": quoted_price,
                "total_paid": net_paid,
                "balance_due": balance_due,
                "buy_price": buy_price,
                "sell_price": sell_price,
                "commission": commission,
            },
            "requirements": [dict(r) for r in requirements],
            "timeline": timeline,
        }
