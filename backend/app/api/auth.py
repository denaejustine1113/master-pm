"""Sign-in for the single owner account. Accounts are created from the command line, never here."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from .. import proxy
from ..domain import auth
from . import schemas as S
from .deps import session, settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


def client_ip(request: Request) -> str:
    """The real client address (see app/proxy.py): recorded on sessions, approvals and the audit log."""
    cfg = request.app.state.settings
    peer = request.client.host if request.client else ""
    return proxy.client_ip(peer, request.headers.get("x-forwarded-for", ""), cfg.trust_proxy, cfg.trusted_proxies)


def is_https(request: Request) -> bool:
    cfg = request.app.state.settings
    peer = request.client.host if request.client else ""
    return request.url.scheme == "https" or proxy.forwarded_https(
        peer, request.headers.get("x-forwarded-proto", ""), cfg.trust_proxy, cfg.trusted_proxies)


def _user_out(u) -> dict[str, Any]:
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "role": u.role}


def _secure(request: Request, mode: str) -> bool:
    if mode in ("true", "false"):
        return mode == "true"
    return is_https(request)


@router.get("/status", response_model=S.AuthStatus)
def status(s: Session = Depends(session)) -> dict[str, Any]:
    """Public: whether the owner account exists yet (it is created with `python -m app.cli create-owner`)."""
    return {"owner_exists": auth.owner(s) is not None}


@router.post("/login", response_model=S.AuthUser, response_model_exclude_none=True, responses={401: {}, 429: {}})
def login(body: LoginIn, request: Request, response: Response, s: Session = Depends(session),
          cfg=Depends(settings)) -> Any:
    ip = client_ip(request)
    throttle: auth.Throttle = request.app.state.login_throttle
    wait = throttle.blocked(ip)
    if wait:
        return JSONResponse(status_code=429, content={"error": "TooManyAttempts", "detail": {"retry_after_s": wait},
                                                      "message": f"Too many failed sign-ins. Try again in {int(wait // 60) + 1} min."})
    res = auth.login(s, body.username, body.password, ip, request.headers.get("user-agent", ""))
    if not res:
        throttle.fail(ip)
        return JSONResponse(status_code=401, content={"error": "Unauthorized", "detail": {},
                                                      "message": "Wrong username or password."})
    throttle.clear(ip)
    u, token = res
    response.set_cookie(auth.COOKIE, token, httponly=True, samesite="strict", secure=_secure(request, cfg.cookie_secure),
                        max_age=int(cfg.session_max_days * 86400), path="/")
    return _user_out(u)


@router.post("/logout", status_code=204)
def logout(request: Request, s: Session = Depends(session)) -> Response:
    auth.logout(s, request.cookies.get(auth.COOKIE))
    r = Response(status_code=204)
    r.delete_cookie(auth.COOKIE, path="/")
    return r


@router.get("/me", response_model=S.AuthUser)
def me(request: Request) -> dict[str, Any]:
    """The signed-in account, plus the address and scheme the server sees for this request (what approvals and
    the audit log will record). Use it to check the proxy setup: client_ip should be your device's address."""
    u = auth.current()
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "role": u.role,
            "client_ip": u.ip, "https": is_https(request)}
