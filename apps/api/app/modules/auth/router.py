from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import APIRouter, Cookie, Header, Request, Response, status
from sqlalchemy import select

from app.core.config import get_settings
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.ratelimit import enforce
from app.modules.auth import service
from app.modules.auth.deps import CurrentUser, DbSession, client_ip
from app.modules.auth.models import User
from app.modules.auth.schemas import LoginRequest, MembershipOut, MeOut, RegisterRequest, TokenResponse, UserOut
from app.modules.orgs.models import Organization, OrganizationMembership

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "kos_refresh"
CSRF_COOKIE = "kos_csrf"
REFRESH_PATH = "/api/v1/auth"


def _set_cookies(response: Response, refresh_token: str) -> None:
    s = get_settings()
    max_age = s.refresh_token_ttl_days * 86400
    response.set_cookie(
        REFRESH_COOKIE,
        refresh_token,
        max_age=max_age,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path=REFRESH_PATH,
        domain=s.cookie_domain,
    )
    # Double-submit CSRF token: readable by JS, must be echoed in X-CSRF-Token on refresh/logout.
    response.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(24),
        max_age=max_age,
        httponly=False,
        secure=s.cookie_secure,
        samesite="lax",
        path="/",
        domain=s.cookie_domain,
    )


def _clear_cookies(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH, domain=s.cookie_domain)
    response.delete_cookie(CSRF_COOKIE, path="/", domain=s.cookie_domain)


def _check_csrf(csrf_cookie: str | None, csrf_header: str | None) -> None:
    if not csrf_cookie or not csrf_header or not secrets.compare_digest(csrf_cookie, csrf_header):
        raise PermissionDeniedError("CSRF token missing or invalid", code="csrf_failed")


def _token_response(issued: service.IssuedTokens) -> TokenResponse:
    return TokenResponse(
        access_token=issued.access_token,
        expires_in=get_settings().access_token_ttl_minutes * 60,
        user=UserOut.model_validate(issued.user),
    )


async def _auth_rate_limit(request: Request) -> None:
    await enforce(f"auth:{client_ip(request)}", limit=get_settings().rate_limit_per_minute_auth)


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, request: Request, response: Response, session: DbSession) -> TokenResponse:
    """Create an account, a personal organization (owner) and a default workspace."""
    await _auth_rate_limit(request)
    issued = await service.register(
        session,
        email=body.email,
        password=body.password,
        full_name=body.full_name,
        org_name=body.organization_name,
        user_agent=request.headers.get("user-agent"),
    )
    _set_cookies(response, issued.refresh_token)
    return _token_response(issued)


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request, response: Response, session: DbSession) -> TokenResponse:
    await _auth_rate_limit(request)
    issued = await service.login(
        session, email=body.email, password=body.password, user_agent=request.headers.get("user-agent")
    )
    _set_cookies(response, issued.refresh_token)
    return _token_response(issued)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    session: DbSession,
    kos_refresh: Annotated[str | None, Cookie()] = None,
    kos_csrf: Annotated[str | None, Cookie()] = None,
    x_csrf_token: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
) -> TokenResponse:
    """Rotate the refresh token (httpOnly cookie) and return a new access token."""
    await _auth_rate_limit(request)
    _check_csrf(kos_csrf, x_csrf_token)
    if not kos_refresh:
        raise AuthenticationError("No refresh token", code="invalid_refresh_token")
    issued = await service.rotate(session, raw_token=kos_refresh, user_agent=request.headers.get("user-agent"))
    _set_cookies(response, issued.refresh_token)
    return _token_response(issued)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response,
    session: DbSession,
    kos_refresh: Annotated[str | None, Cookie()] = None,
    kos_csrf: Annotated[str | None, Cookie()] = None,
    x_csrf_token: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
) -> Response:
    _check_csrf(kos_csrf, x_csrf_token)
    if kos_refresh:
        await service.logout(session, raw_token=kos_refresh)
    _clear_cookies(response)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.get("/me", response_model=MeOut)
async def me(user: CurrentUser, session: DbSession) -> MeOut:
    db_user = await session.get(User, user.user_id)
    rows = (
        await session.execute(
            select(OrganizationMembership, Organization)
            .join(Organization, Organization.id == OrganizationMembership.org_id)
            .where(OrganizationMembership.user_id == user.user_id)
            .order_by(Organization.created_at)
        )
    ).all()
    return MeOut(
        user=UserOut.model_validate(db_user),
        memberships=[MembershipOut(org_id=o.id, org_name=o.name, org_slug=o.slug, role=m.role) for m, o in rows],
    )
