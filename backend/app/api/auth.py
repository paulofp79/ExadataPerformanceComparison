"""Login for network access: state, login, logout. Logins are created with `python -m app set-login`."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ..auth import AUTH_COOKIE, CSRF_COOKIE, IDLE_S, AuthStore, verify_password

router = APIRouter(prefix="/api/auth")
log = logging.getLogger("exacompare.auth")


def store(request: Request) -> AuthStore:
    return request.app.state.auth


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.get("/state")
def state(request: Request):
    s = store(request).get(request.cookies.get(AUTH_COOKIE))
    st = request.app.state.settings
    return {"auth_enabled": st.auth, "user": s.user if s else None, "tls": st.tls}


class LoginIn(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(body: LoginIn, request: Request):
    st, ip = store(request), client_ip(request)
    if not request.app.state.settings.auth:
        return JSONResponse({"error": "Login is off on this server (it listens on loopback only)."}, status_code=400)
    wait = st.locked_for(ip)
    if wait > 0:
        return JSONResponse({"error": f"Too many failed logins; try again in {int(wait) + 1} s."}, status_code=429)
    if not verify_password(body.password, request.app.state.db.login_hash(body.username)):
        st.failed(ip)
        log.warning("failed login for %r from %s", body.username[:32], ip)
        return JSONResponse({"error": "Wrong user name or password."}, status_code=401)
    st.succeeded(ip)
    token, sess = st.create(body.username)
    log.info("login %s from %s", body.username, ip)
    secure = request.app.state.settings.secure_cookies
    out = JSONResponse({"user": sess.user, "csrf": sess.csrf})
    out.set_cookie(AUTH_COOKIE, token, max_age=IDLE_S, httponly=True, samesite="strict", secure=secure, path="/")
    # readable by the page on purpose: it sends the value back in X-CSRF-Token (double submit)
    out.set_cookie(CSRF_COOKIE, sess.csrf, max_age=IDLE_S, httponly=False, samesite="strict", secure=secure, path="/")
    return out


@router.post("/logout")
def logout(request: Request):
    store(request).drop(request.cookies.get(AUTH_COOKIE))
    out = JSONResponse({"user": None})
    out.delete_cookie(AUTH_COOKIE, path="/")
    out.delete_cookie(CSRF_COOKIE, path="/")
    return out
