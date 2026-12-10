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
import re
import secrets
import shutil
import threading
from typing import Optional
from urllib.parse import urlencode

import requests
from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from backend.schemas import (
    AccountView,
    AuthMethods,
    DeleteAccountRequest,
    ErrorResponse,
    LoginRequest,
    MailRequest,
    MailSent,
    NewPasswordRequest,
    PasswordChangeRequest,
    ProfileRequest,
    RegisterRequest,
    ResetRequest,
    SessionsEnded,
    SessionsView,
    SignedOut,
    TokenRequest,
)
from src import accounts, config, mailer, workspace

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

def _signed_in(response, user: dict, request: Optional[Request] = None) -> None:
    agent = request.headers.get("user-agent") if request is not None else None
    token = accounts.new_session(user["id"], agent)
    response.set_cookie(SESSION_COOKIE, token, max_age=config.SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=config.COOKIE_SECURE, path="/")


def _view(user: dict) -> dict:
    view = {k: user[k] for k in ("email", "name", "password", "google", "computer_owner", "email_verified")}
    return {**view, "photo": bool(user.get("photo"))}


def _refused(e: accounts.AccountError) -> JSONResponse:
    status = {"email_taken": 409, "too_many_attempts": 429, "wrong_credentials": 401,
              "google_account": 401, "wrong_password": 403, "wrong_confirmation": 403,
              "computer_owner": 409, "not_found": 404, "already_verified": 409,
              "mail_off": 503, "mail_failed": 502, "too_many_mails": 429}.get(e.code, 400)
    return JSONResponse({"detail": str(e), "code": e.code}, status_code=status)


# ─── Routes ──────────────────────────────────────────────

def google_configured() -> bool:
    return bool(config.GOOGLE_OAUTH_CLIENT_ID and config.GOOGLE_OAUTH_CLIENT_SECRET)


@router.get("/methods", response_model=AuthMethods)
def methods():
    """What the sign-in page offers: Google only when its OAuth client is set; first: no account yet."""
    return {"password": True, "google": google_configured(), "mail": mailer.configured(),
            "first": accounts.count() == 0}


@router.get("/me", response_model=AccountView, responses={401: {"model": ErrorResponse}})
def me(request: Request):
    user = current_user(request)
    if user is None:
        raise HTTPException(401, detail="Sign in to continue.")
    return _view(user)


@router.post("/register", response_model=AccountView, status_code=201,
             responses={400: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
def register(req: RegisterRequest, request: Request):
    try:
        user = accounts.create_account(req.email, req.password, req.name)
    except accounts.AccountError as e:
        return _refused(e)
    logger.info("Account created (%s)", "computer owner" if user["computer_owner"] else "new workspace")
    response = JSONResponse(_view(user), status_code=201)
    _signed_in(response, user, request)
    return response


@router.post("/login", response_model=AccountView,
             responses={401: {"model": ErrorResponse}, 429: {"model": ErrorResponse}})
def login(req: LoginRequest, request: Request):
    try:
        user = accounts.authenticate(req.email, req.password)
    except accounts.AccountError as e:
        return _refused(e)
    response = JSONResponse(_view(user))
    _signed_in(response, user, request)
    return response


@router.post("/logout", response_model=SignedOut)
def logout(request: Request):
    accounts.end_session(request.cookies.get(SESSION_COOKIE))
    response = JSONResponse({"signed_out": True})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


# ─── The account: profile, password, sessions, deletion ──

def _me(request: Request) -> dict:
    user = current_user(request)
    if user is None:
        raise HTTPException(401, detail="Sign in to continue.")
    return user


@router.patch("/me", response_model=AccountView, responses={401: {"model": ErrorResponse}})
def update_profile(body: ProfileRequest, request: Request):
    return _view(accounts.rename(_me(request)["id"], body.name))


@router.get("/me/photo", include_in_schema=False)
def photo(request: Request):
    found = accounts.photo_file(_me(request)["id"])
    if found is None:
        raise HTTPException(404, detail="No photo.")
    path, media_type = found
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, max-age=86400"})


@router.put("/me/photo", response_model=AccountView,
            responses={400: {"model": ErrorResponse}, 401: {"model": ErrorResponse}})
async def set_photo(request: Request, file: UploadFile = File(...)):
    user = _me(request)
    data = await file.read(accounts.MAX_PHOTO_BYTES + 1)
    try:
        return _view(accounts.set_photo(user["id"], data, file.content_type or ""))
    except accounts.AccountError as e:
        return _refused(e)


@router.delete("/me/photo", response_model=AccountView, responses={401: {"model": ErrorResponse}})
def remove_photo(request: Request):
    return _view(accounts.set_photo(_me(request)["id"], None))


@router.post("/password", response_model=AccountView,
             responses={400: {"model": ErrorResponse}, 403: {"model": ErrorResponse}})
def change_password(body: PasswordChangeRequest, request: Request):
    """The current password checked, the new one set; the other sessions end."""
    user = _me(request)
    try:
        changed = accounts.change_password(user["id"], body.current, body.new, request.cookies.get(SESSION_COOKIE))
    except accounts.AccountError as e:
        return _refused(e)
    logger.info("Password changed; the other sessions ended")
    return _view(changed)


@router.get("/sessions", response_model=SessionsView, responses={401: {"model": ErrorResponse}})
def list_sessions(request: Request):
    user = _me(request)
    return {"sessions": accounts.sessions(user["id"], request.cookies.get(SESSION_COOKIE))}


@router.post("/sessions/end-others", response_model=SessionsEnded, responses={401: {"model": ErrorResponse}})
def end_other_sessions(request: Request):
    return {"ended": accounts.end_other_sessions(_me(request)["id"], request.cookies.get(SESSION_COOKIE))}


@router.delete("/sessions/{session_id}", response_model=SessionsEnded,
               responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}})
def end_one_session(session_id: str, request: Request):
    if not accounts.end_session_by_id(_me(request)["id"], session_id):
        raise HTTPException(404, detail="This session has already ended.")
    return {"ended": 1}


# ─── E-mails: address check, forgotten password ──────────

def _mail(user: dict, kind: str, lang: str) -> None:
    """The e-mail with a link to the interface (#verify=… or #reset=…, read by its JavaScript)."""
    link = f"{config.FRONTEND_URL}/#{kind}={accounts.mail_token(user, kind)}"
    mailer.send(user["email"], *mailer.compose(kind, lang, user["email"], user.get("name"), link))


@router.post("/verify/send", response_model=MailSent,
             responses={409: {"model": ErrorResponse}, 429: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
def send_verification(body: MailRequest, request: Request):
    user = _me(request)
    try:
        if user["email_verified"]:
            raise accounts.AccountError("already_verified", "This address is already confirmed.")
        if not mailer.configured():
            raise accounts.AccountError("mail_off", "E-mail sending is not set up on this server.")
        if not accounts.may_send_mail(user["email"]):
            raise accounts.AccountError("too_many_mails", "Several e-mails were just sent. Wait a few minutes.")
        try:
            _mail(user, "verify", body.lang)
        except mailer.MailError as e:
            raise accounts.AccountError("mail_failed", str(e)) from e
    except accounts.AccountError as e:
        return _refused(e)
    return {"sent": True}


@router.post("/verify", response_model=AccountView, responses={400: {"model": ErrorResponse}})
def verify(body: TokenRequest):
    """The link of the e-mail, opened in any browser (no session needed)."""
    try:
        return _view(accounts.verify_email(body.token))
    except accounts.AccountError as e:
        return _refused(e)


@router.post("/reset/request", response_model=MailSent, responses={503: {"model": ErrorResponse}})
def request_reset(body: ResetRequest):
    """
    Forgotten password: an e-mail with a link if an account uses this address.
    The answer is the same either way, and comes before the e-mail is sent,
    so it says nothing of which addresses have an account.
    """
    if not mailer.configured():
        return _refused(accounts.AccountError("mail_off", "E-mail sending is not set up on this server."))
    user = accounts.find_by_email(body.email)
    if user is not None and accounts.may_send_mail(user["email"]):
        def send():
            try:
                _mail(user, "reset", body.lang)
            except mailer.MailError:
                logger.warning("Reset e-mail not sent")
        threading.Thread(target=send, daemon=True, name="reset-mail").start()
    return {"sent": True}


@router.post("/reset", response_model=AccountView, responses={400: {"model": ErrorResponse}})
def reset(body: NewPasswordRequest, request: Request):
    """The new password from the e-mail's link: every session ends, then this browser is signed in."""
    try:
        user = accounts.reset_password(body.token, body.password)
    except accounts.AccountError as e:
        return _refused(e)
    logger.info("Password reset from an e-mail link")
    response = JSONResponse(_view(user))
    _signed_in(response, user, request)
    return response


def erase_workspace(workspace_id: str) -> None:
    """
    Every piece of data of an account's workspace: its Qdrant collection, then
    its folder (documents registry, conversations, notes, settings, Drive
    tokens). Raises before anything is lost when Qdrant cannot be reached.
    """
    if workspace_id == workspace.LOCAL or not workspace.valid(workspace_id):
        raise ValueError("Only an account's own workspace is erased")
    from src.retrieval import qdrant_store
    with workspace.using(workspace_id):
        if qdrant_store.get_client().collection_exists(workspace.collection()):
            qdrant_store.drop_collection()
    folder = workspace.USERS_DIR / workspace_id
    if folder.is_dir():
        shutil.rmtree(folder)


@router.post("/delete", response_model=SignedOut,
             responses={403: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
def delete_account(body: DeleteAccountRequest, request: Request):
    """The account and all its data, after its password (or, for Google, its address) is typed again."""
    user = _me(request)
    try:
        accounts.check_deletion(user["id"], body.confirmation)
    except accounts.AccountError as e:
        return _refused(e)
    try:
        erase_workspace(user["workspace"])
    except Exception as e:
        logger.exception("Workspace of a deleted account not erased")
        raise HTTPException(503, detail="Your data could not all be removed now (the document index or a file "
                                        "is busy). Your account is still there: try again in a moment.") from e
    accounts.delete_account(user["id"])
    logger.info("Account deleted with its workspace")
    response = JSONResponse({"signed_out": True})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


# ─── Google ──────────────────────────────────────────────

def _api_prefix(request: Request) -> str:
    """
    The path a reverse proxy puts before the API, from its X-Forwarded-Prefix
    header (the nginx of the Docker image serves the API under /api); empty
    when the API is reached directly. Only a plain path is accepted.
    """
    prefix = request.headers.get("x-forwarded-prefix", "").rstrip("/")
    return prefix if re.fullmatch(r"(/[A-Za-z0-9._-]+)+", prefix) else ""


def _callback_url(request: Request) -> str:
    """The address Google sends the browser back to, as the browser sees the API."""
    return str(request.base_url).rstrip("/") + _api_prefix(request) + "/auth/google/callback"


def _state_path(request: Request) -> str:
    return _api_prefix(request) + "/auth/google"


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
                        secure=config.COOKIE_SECURE, path=_state_path(request))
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
    response.delete_cookie(STATE_COOKIE, path=_state_path(request))
    _signed_in(response, user, request)
    return response
