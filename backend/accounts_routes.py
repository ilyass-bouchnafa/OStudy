"""
backend/accounts_routes.py

Sign-in: /auth/* (create an account, sign in with a password or with Google,
sign out), and `bind_account`, the dependency every other route goes
through: no session, no data (401); with one, the request works in the
account's workspace (src/workspace.py).

The session is an HttpOnly cookie (SameSite=Lax, Secure once served over
HTTPS): the interface's JavaScript never reads it, and another site's page
cannot send a request that carries it.
"""
from __future__ import annotations

import logging
import secrets
from typing import Optional
from urllib.parse import urlencode

import requests
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from backend.schemas import AccountView, AuthMethods, ErrorResponse, LoginRequest, RegisterRequest, SignedOut
from src import accounts, config, workspace

logger = logging.getLogger("ostudy.auth")

SESSION_COOKIE = "ostudy_session"
STATE_COOKIE = "ostudy_google_state"
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_SCOPES = "openid email profile"

# Reached without a session: the sign-in itself, and the server's state for the "offline" notice
PUBLIC_PATHS = ("/auth/", "/health")

router = APIRouter(prefix="/auth", tags=["accounts"])


# ─── The dependency of every route ───────────────────────

async def bind_account(request: Request) -> None:
    """
    Every route but PUBLIC_PATHS: the account of the session cookie, whose
    workspace the request then reads and writes; 401 without one.
    /health: public, and bound to the account when there is a session.
    """
    path = request.url.path
    user = accounts.session_user(request.cookies.get(SESSION_COOKIE))
    if user is not None:
        request.state.user = user
        workspace.bind(user["workspace"])
        return
    if not path.startswith(PUBLIC_PATHS):
        raise HTTPException(401, detail="Sign in to continue.")


def current_user(request: Request) -> Optional[dict]:
    return getattr(request.state, "user", None)


# ─── Cookies ─────────────────────────────────────────────

def _signed_in(response, user: dict) -> None:
    token = accounts.new_session(user["id"])
    response.set_cookie(SESSION_COOKIE, token, max_age=config.SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=config.COOKIE_SECURE, path="/")


def _view(user: dict) -> dict:
    return {k: user[k] for k in ("email", "name", "password", "google", "computer_owner")}


def _refused(e: accounts.AccountError) -> JSONResponse:
    status = {"email_taken": 409, "too_many_attempts": 429, "wrong_credentials": 401,
              "google_account": 401}.get(e.code, 400)
    return JSONResponse({"detail": str(e), "code": e.code}, status_code=status)


# ─── Routes ──────────────────────────────────────────────

def google_configured() -> bool:
    return bool(config.GOOGLE_OAUTH_CLIENT_ID and config.GOOGLE_OAUTH_CLIENT_SECRET)


@router.get("/methods", response_model=AuthMethods)
def methods():
    """What the sign-in page offers: Google only when its OAuth client is set; first: no account yet."""
    return {"password": True, "google": google_configured(), "first": accounts.count() == 0}


@router.get("/me", response_model=AccountView, responses={401: {"model": ErrorResponse}})
def me(request: Request):
    user = current_user(request)
    if user is None:
        raise HTTPException(401, detail="Sign in to continue.")
    return _view(user)


@router.post("/register", response_model=AccountView, status_code=201,
             responses={400: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
def register(req: RegisterRequest):
    try:
        user = accounts.create_account(req.email, req.password, req.name)
    except accounts.AccountError as e:
        return _refused(e)
    logger.info("Account created (%s)", "computer owner" if user["computer_owner"] else "new workspace")
    response = JSONResponse(_view(user), status_code=201)
    _signed_in(response, user)
    return response


@router.post("/login", response_model=AccountView,
             responses={401: {"model": ErrorResponse}, 429: {"model": ErrorResponse}})
def login(req: LoginRequest):
    try:
        user = accounts.authenticate(req.email, req.password)
    except accounts.AccountError as e:
        return _refused(e)
    response = JSONResponse(_view(user))
    _signed_in(response, user)
    return response


@router.post("/logout", response_model=SignedOut)
def logout(request: Request):
    accounts.end_session(request.cookies.get(SESSION_COOKIE))
    response = JSONResponse({"signed_out": True})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


# ─── Google ──────────────────────────────────────────────

def _callback_url(request: Request) -> str:
    return str(request.url_for("google_callback"))


def _back_to_app(error: Optional[str] = None) -> RedirectResponse:
    """The interface again; a sign-in that failed says why in the address (#signin=<code>)."""
    return RedirectResponse(config.FRONTEND_URL + "/" + (f"#signin={error}" if error else ""), status_code=303)


@router.get("/google/start", include_in_schema=False)
def google_start(request: Request):
    """Google's page (address and name only: openid, email, profile), back to /auth/google/callback."""
    if not google_configured():
        raise HTTPException(404, detail="Google sign-in is not set up on this server.")
    state = secrets.token_urlsafe(24)
    query = urlencode({"client_id": config.GOOGLE_OAUTH_CLIENT_ID, "redirect_uri": _callback_url(request),
                       "response_type": "code", "scope": GOOGLE_SCOPES, "state": state,
                       "prompt": "select_account"})
    response = RedirectResponse(f"{GOOGLE_AUTH_URL}?{query}", status_code=303)
    response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax",
                        secure=config.COOKIE_SECURE, path="/auth/google")
    return response


def _google_identity(code: str, redirect_uri: str) -> dict:
    """The code exchanged for Google's id token, its signature and audience checked."""
    from google.auth.transport.requests import Request as GoogleRequest
    from google.oauth2 import id_token

    reply = requests.post(GOOGLE_TOKEN_URL, data={
        "code": code, "client_id": config.GOOGLE_OAUTH_CLIENT_ID,
        "client_secret": config.GOOGLE_OAUTH_CLIENT_SECRET, "redirect_uri": redirect_uri,
        "grant_type": "authorization_code"}, timeout=15)
    reply.raise_for_status()
    return id_token.verify_oauth2_token(reply.json()["id_token"], GoogleRequest(), config.GOOGLE_OAUTH_CLIENT_ID)


@router.get("/google/callback", name="google_callback", include_in_schema=False)
def google_callback(request: Request, code: Optional[str] = None, state: Optional[str] = None,
                    error: Optional[str] = None):
    expected = request.cookies.get(STATE_COOKIE)
    if error or not code:
        return _back_to_app("google_cancelled")
    if not expected or not state or not secrets.compare_digest(expected, state):
        return _back_to_app("google_failed")
    try:
        identity = _google_identity(code, _callback_url(request))
        user = accounts.google_account(identity.get("sub"), identity.get("email", ""),
                                       bool(identity.get("email_verified")), identity.get("name"))
    except accounts.AccountError as e:
        return _back_to_app(e.code)
    except Exception:
        logger.exception("Google sign-in failed")
        return _back_to_app("google_failed")
    response = _back_to_app()
    response.delete_cookie(STATE_COOKIE, path="/auth/google")
    _signed_in(response, user)
    return response
