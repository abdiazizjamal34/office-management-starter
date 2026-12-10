from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from app.config import settings
from app.database import get_connection

bearer = HTTPBearer(auto_error=True)


def current_user(credentials: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )
        user_id = int(payload["sub"])
        organization_id = int(payload["org"])
    except (JWTError, KeyError, TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    with get_connection() as conn:
        user = conn.execute(
            """SELECT id, telegram_id, full_name, email, organization_id, is_active
               FROM users WHERE id = %s AND organization_id = %s""",
            (user_id, organization_id),
        ).fetchone()
        if not user or not user["is_active"]:
            raise HTTPException(status_code=401, detail="User is inactive or no longer exists")
        roles = conn.execute(
            """SELECT r.name FROM user_roles ur JOIN roles r ON r.id = ur.role_id
               WHERE ur.user_id = %s AND ur.organization_id = %s""",
            (user_id, organization_id),
        ).fetchall()
    user["roles"] = [row["name"] for row in roles]
    return user


def require_roles(*allowed_roles: str):
    def checker(user: dict = Depends(current_user)) -> dict:
        if not set(user["roles"]).intersection(allowed_roles):
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user
    return checker


def require_permission(permission_code: str):
    def checker(user: dict = Depends(current_user)) -> dict:
        with get_connection() as conn:
            allowed = conn.execute(
                """SELECT 1 FROM user_roles ur
                   JOIN role_permissions rp ON rp.role_id = ur.role_id
                   JOIN permissions p ON p.id = rp.permission_id
                   WHERE ur.user_id = %s AND ur.organization_id = %s AND p.code = %s
                   LIMIT 1""",
                (user["id"], user["organization_id"], permission_code),
            ).fetchone()
        if not allowed:
            raise HTTPException(status_code=403, detail="Missing permission: " + permission_code)
        return user
    return checker
