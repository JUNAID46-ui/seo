"""Dashboard users, login and role-based access (admin, team, client).

How it fits the existing security:

* Every API call still needs the shared WAT_API_TOKEN (api/auth.py). The
  dashboard's server-side proxy adds it; browsers never see it.
* On top of that, once at least one user exists, every call must also
  carry a signed session (header ``X-WAT-Session``). The dashboard proxy
  keeps the session in an httpOnly cookie and forwards it, so page
  JavaScript never sees the session either.
* With no users the tool works exactly as before (single-user mode,
  everyone is admin). The first account is created on the login page
  ("Create the first admin") and becomes the admin.

Roles:

* admin: everything, including Settings and Users.
* team: everything except changing Settings and managing Users.
* client: read-only view of the sites assigned to them (overview,
  problems, reports, checklist, progress, chat), nothing else.

WAT_MULTI_USER=off disables the user layer entirely (the test suite sets
it); "auto" (default) switches it on as soon as a user exists.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.models import USER_ROLES, Crawl, User
from db.session import SessionLocal

SESSION_HOURS = 12
PBKDF2_ROUNDS = 260_000
MIN_PASSWORD = 8

# ---------------------------------------------------------------- passwords


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt, dk = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        got = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), int(rounds))
        return hmac.compare_digest(got, base64.b64decode(dk))
    except (ValueError, TypeError):
        return False


# ---------------------------------------------------------------- sessions


def _secret() -> bytes:
    explicit = os.environ.get("WAT_SESSION_SECRET", "").strip()
    if explicit:
        return explicit.encode()
    base = os.environ.get("WAT_API_TOKEN", "").strip() or "wat-dev-only"
    return hashlib.sha256(b"wat-session:" + base.encode()).digest()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_session(user: User, hours: int = SESSION_HOURS) -> str:
    payload = _b64(json.dumps({"uid": user.id, "tv": user.token_version, "exp": int(time.time()) + hours * 3600}).encode())
    sig = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def read_session(token: str | None) -> dict | None:
    if not token or "." not in token:
        return None
    payload, sig = token.rsplit(".", 1)
    want = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, want):
        return None
    try:
        data = json.loads(_unb64(payload))
    except (ValueError, json.JSONDecodeError):
        return None
    if int(data.get("exp", 0)) < time.time():
        return None
    return data


# ---------------------------------------------------------------- mode

_mode_lock = threading.Lock()
_mode = {"enabled": False, "at": 0.0, "known": False}
MODE_TTL_S = 10


def _mode_setting() -> str:
    return os.environ.get("WAT_MULTI_USER", "auto").lower()


def users_enabled(s: Session | None = None) -> bool:
    setting = _mode_setting()
    if setting in ("off", "0", "false"):
        return False
    if setting in ("on", "1", "true"):
        return True
    if s is None and time.monotonic() - _mode["at"] < MODE_TTL_S:
        return _mode["enabled"]
    own = s is None
    try:
        s = s or SessionLocal()
        n = s.scalar(select(func.count(User.id)).where(User.active.is_(True))) or 0
        with _mode_lock:
            _mode.update(enabled=n > 0, at=time.monotonic(), known=True)
    except Exception:  # noqa: BLE001
        # Database trouble: once users are known to exist, stay locked
        # (fail closed); before that, keep single-user behaviour.
        with _mode_lock:
            _mode["at"] = time.monotonic()
    finally:
        if own and s is not None:
            s.close()
    return _mode["enabled"]


def _invalidate_mode() -> None:
    with _mode_lock:
        _mode["at"] = 0.0


# ---------------------------------------------------------------- access rules

_CRAWL = re.compile(r"^/api/(?:crawls|ai/review)/(\d+)(?:/|$)")
_SITE = re.compile(r"^/api/sites/(\d+)(?:/|$)")
PUBLIC = ("/api/health", "/api/auth/")
ADMIN_ONLY = (re.compile(r"^/api/users"), re.compile(r"^/api/settings"))
CLIENT_POSTS = (re.compile(r"^/api/crawls/\d+/chat$"), re.compile(r"^/api/sites/\d+/checklist/"))
# Client users may read the crawl/site paths of their own sites and these.
CLIENT_GETS = (re.compile(r"^/api/sites$"), re.compile(r"^/api/crawls$"), re.compile(r"^/api/ai/status$"),
               re.compile(r"^/api/compare$"), re.compile(r"^/api/me/"))


def _crawl_site(s: Session, crawl_id: int) -> int | None:
    return s.scalar(select(Crawl.site_id).where(Crawl.id == crawl_id))


def check_access(user: dict, method: str, path: str, s: Session) -> str | None:
    """None when allowed, else the reason for a 403."""
    role = user["role"]
    if role == "admin":
        return None
    if any(p.match(path) for p in ADMIN_ONLY):
        if role == "team" and method == "GET" and path.startswith("/api/settings"):
            return None  # team can see (masked) settings, not change them
        return "Only an admin can do this."
    if role == "team":
        return None
    # client
    allowed_sites = set(user.get("site_ids") or [])
    m = _CRAWL.match(path)
    sid = None
    if m:
        sid = _crawl_site(s, int(m.group(1)))
    else:
        m = _SITE.match(path)
        if m:
            sid = int(m.group(1))
    if sid is not None:
        if sid not in allowed_sites:
            return "This site is not shared with your account."
        if method == "GET" or any(p.match(path) for p in CLIENT_POSTS):
            # A client can read reports and ask the chat, not delete or re-crawl.
            if re.search(r"/(cancel|delete|ai-fixes|schedule|visibility|traffic|wordpress)", path) and method != "GET":
                return "Client accounts are read-only."
            return None
        return "Client accounts are read-only."
    if method == "GET" and any(p.match(path) for p in CLIENT_GETS):
        return None
    return "Client accounts are read-only."


class UserAccessMiddleware:
    """Pure ASGI middleware: attach request.state.user and enforce roles."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/") or scope["path"].startswith(PUBLIC):
            scope.setdefault("state", {})["user"] = None
            return await self.app(scope, receive, send)
        import anyio

        def _resolve():
            if not users_enabled():
                return None, None
            headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
            data = read_session(headers.get("x-wat-session"))
            if not data:
                return None, (401, "login_required", "Please log in.")
            with SessionLocal() as s:
                u = s.get(User, int(data["uid"]))
                if not u or not u.active or u.token_version != data.get("tv"):
                    return None, (401, "login_required", "Your session has ended. Please log in again.")
                user = {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "site_ids": list(u.site_ids or [])}
                why = check_access(user, scope["method"], scope["path"], s)
                if why:
                    return user, (403, "forbidden", why)
                return user, None

        user, err = await anyio.to_thread.run_sync(_resolve)
        if err:
            code, kind, msg = err
            resp = JSONResponse({"detail": msg, "code": kind}, status_code=code)
            return await resp(scope, receive, send)
        scope.setdefault("state", {})["user"] = user
        return await self.app(scope, receive, send)


def current_user(request: Request) -> dict | None:
    return getattr(request.state, "user", None)


def visible_site_ids(request: Request) -> set[int] | None:
    """Site ids a client may see, or None for everyone else (no filter)."""
    u = current_user(request)
    if u and u["role"] == "client":
        return set(u.get("site_ids") or [])
    return None


# ---------------------------------------------------------------- endpoints
router = APIRouter()


def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


_fails: dict[str, deque] = defaultdict(deque)
MAX_FAILS_PER_MIN = 5


def _too_many(email: str) -> bool:
    q = _fails[email]
    now = time.monotonic()
    while q and now - q[0] > 60:
        q.popleft()
    return len(q) >= MAX_FAILS_PER_MIN


def _user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role,
            "site_ids": list(u.site_ids or []), "active": u.active}


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class LoginIn(BaseModel):
    email: str
    password: str


class SetupIn(BaseModel):
    email: str
    password: str = Field(min_length=MIN_PASSWORD)
    name: str = ""


@router.get("/api/auth/state")
def auth_state(request: Request, s: Session = Depends(db)):
    off = _mode_setting() in ("off", "0", "false")
    enabled = False if off else users_enabled(s)
    data = read_session(request.headers.get("x-wat-session"))
    me = None
    if enabled and data:
        u = s.get(User, int(data["uid"]))
        if u and u.active and u.token_version == data.get("tv"):
            me = _user_out(u)
    # needs_setup: user accounts are possible but none exists yet, so the
    # dashboard offers "Create the first admin" (optional: the tool keeps
    # working in single-user mode until then).
    has_users = bool(s.scalar(select(func.count(User.id)))) if not off else True
    return {"multi_user": enabled, "needs_setup": (not off) and not has_users, "user": me}


@router.post("/api/auth/setup")
def setup(body: SetupIn, s: Session = Depends(db)):
    if s.scalar(select(func.count(User.id))):
        raise HTTPException(409, "An admin already exists. Log in instead.")
    email = body.email.strip().lower()
    if not _EMAIL.match(email):
        raise HTTPException(400, "Enter a valid email address.")
    u = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password), role="admin", site_ids=[])
    s.add(u)
    s.commit()
    _invalidate_mode()
    return {"token": make_session(u), "user": _user_out(u)}


@router.post("/api/auth/login")
def login(body: LoginIn, s: Session = Depends(db)):
    email = body.email.strip().lower()
    if _too_many(email):
        raise HTTPException(429, "Too many wrong passwords. Wait a minute and try again.")
    u = s.scalar(select(User).where(User.email == email))
    if not u or not u.active or not verify_password(body.password, u.password_hash):
        _fails[email].append(time.monotonic())
        raise HTTPException(401, "Wrong email or password.")
    _fails.pop(email, None)
    return {"token": make_session(u), "user": _user_out(u)}


@router.post("/api/auth/logout")
def logout():
    return {"ok": True}


class UserIn(BaseModel):
    email: str
    name: str = ""
    password: str = Field(min_length=MIN_PASSWORD)
    role: str = "team"
    site_ids: list[int] = []


class UserPatch(BaseModel):
    name: str | None = None
    password: str | None = Field(default=None, min_length=MIN_PASSWORD)
    role: str | None = None
    site_ids: list[int] | None = None
    active: bool | None = None


@router.get("/api/users")
def list_users(s: Session = Depends(db)):
    return {"users": [_user_out(u) for u in s.scalars(select(User).order_by(User.id))]}


@router.post("/api/users", status_code=201)
def create_user(body: UserIn, s: Session = Depends(db)):
    email = body.email.strip().lower()
    if not _EMAIL.match(email):
        raise HTTPException(400, "Enter a valid email address.")
    if body.role not in USER_ROLES:
        raise HTTPException(400, f"Role must be one of {', '.join(USER_ROLES)}.")
    if s.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "A user with this email already exists.")
    u = User(email=email, name=body.name.strip(), password_hash=hash_password(body.password),
             role=body.role, site_ids=sorted(set(body.site_ids)))
    s.add(u)
    s.commit()
    _invalidate_mode()
    return _user_out(u)


def _admins_left(s: Session, excluding: int) -> int:
    return s.scalar(select(func.count(User.id)).where(User.role == "admin", User.active.is_(True), User.id != excluding)) or 0


@router.patch("/api/users/{user_id}")
def update_user(user_id: int, body: UserPatch, s: Session = Depends(db)):
    u = s.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    demote = (body.role is not None and body.role != "admin") or body.active is False
    if u.role == "admin" and demote and _admins_left(s, u.id) == 0:
        raise HTTPException(400, "Keep at least one active admin.")
    bump = False
    if body.name is not None:
        u.name = body.name.strip()
    if body.password:
        u.password_hash = hash_password(body.password)
        bump = True
    if body.role is not None:
        if body.role not in USER_ROLES:
            raise HTTPException(400, f"Role must be one of {', '.join(USER_ROLES)}.")
        bump = bump or body.role != u.role
        u.role = body.role
    if body.site_ids is not None:
        u.site_ids = sorted(set(body.site_ids))
    if body.active is not None:
        bump = bump or body.active != u.active
        u.active = body.active
    if bump:
        u.token_version = (u.token_version or 1) + 1
    s.commit()
    _invalidate_mode()
    return _user_out(u)


@router.delete("/api/users/{user_id}")
def delete_user(user_id: int, s: Session = Depends(db)):
    u = s.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    if u.role == "admin" and _admins_left(s, u.id) == 0:
        raise HTTPException(400, "Keep at least one active admin.")
    s.delete(u)
    s.commit()
    _invalidate_mode()
    return {"deleted": user_id}
