from datetime import datetime, timedelta, timezone
from typing import Literal

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ValidationError

ISSUER = "kyc-agent"
AUDIENCE = "kyc-agent-api"
ALGORITHM = "HS256"

bearer = HTTPBearer(auto_error=False)  # we raise our own 401 so the behaviour is uniform


class Principal(BaseModel):
    """Who is calling. Built ONLY from a verified token, never from the request body."""

    user_id: str
    role: Literal["submitter", "analyst", "senior_analyst", "auditor", "customer"]


def issue_token(user_id: str, role: str, secret: str, minutes: int = 60) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        "sub": user_id, "role": role, "iss": ISSUER, "aud": AUDIENCE,
        "iat": now, "exp": now + timedelta(minutes=minutes),
    }
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def get_principal(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> Principal:
    unauthorized = HTTPException(
        status_code=401, detail="Invalid or missing token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if creds is None:
        raise unauthorized
    try:
        claims = jwt.decode(
            creds.credentials,
            request.app.state.settings.jwt_secret,
            algorithms=[ALGORITHM],  # pinned: never trust the algorithm named in the token
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": ["exp", "sub", "role"]},
        )
        return Principal(user_id=claims["sub"], role=claims["role"])
    except (jwt.PyJWTError, ValidationError):
        raise unauthorized from None


def require_roles(*allowed: str):
    def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.role not in allowed:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return principal

    return dependency
