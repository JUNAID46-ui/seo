"""Shared-token authentication for the WAT API (P1-07).

Every /api route except /api/health requires the header::

    Authorization: Bearer <WAT_API_TOKEN>

The token comes from the ``WAT_API_TOKEN`` environment variable (.env),
read at request time so a rotation takes effect without rebuilding
anything and tests can swap it with monkeypatched env vars. The check
is a FastAPI dependency (``require_api_token``), attached to the routes
in api/main.py and to the spider / chat / AI-review routers at the
include_router call there, so it covers the real app. It fails closed:

* ``WAT_API_TOKEN`` unset or empty -> 503, telling the operator to set
  it (generate with ``openssl rand -hex 32`` and paste it into .env).
* token missing or wrong -> 401. Comparison is constant-time
  (secrets.compare_digest) so a wrong token leaks nothing about the
  right one through timing.

/api/health stays public on purpose: load balancers and Docker
healthchecks must be able to reach it without a credential.

The token must never ship to browser JavaScript. The dashboard calls
the API through its server-side proxy route
(dashboard/app/api/wat/[...path]/route.js), which adds this header
from process.env.WAT_API_TOKEN; dashboard/lib/api.js only ever talks
to that same-origin proxy.
"""
import os
import secrets

from fastapi import Header, HTTPException

_MISSING_TOKEN_DETAIL = (
    "WAT_API_TOKEN is not set on the server. Set it in .env "
    "(generate one with: openssl rand -hex 32) and restart the API."
)


def get_configured_token() -> str | None:
    """The configured API token, or None when it is unset/empty.

    Read at request time (not import time) so tests can set or clear
    the variable per test and a rotation needs no restart of the
    module, only of the process that already reads env at startup.
    """
    token = os.environ.get("WAT_API_TOKEN", "").strip()
    return token or None


def require_api_token(authorization: str | None = Header(default=None)) -> None:
    """FastAPI dependency: allow the request only with a valid token.

    Raises 503 when no token is configured (fail closed, with the fix
    in the message) and 401 when the header is missing, malformed, or
    does not match. Returns None on success; the return value carries
    nothing, the token itself is never echoed back.
    """
    token = get_configured_token()
    if token is None:
        raise HTTPException(status_code=503, detail=_MISSING_TOKEN_DETAIL)
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Missing Authorization header. Send: Authorization: Bearer <WAT_API_TOKEN>.",
        )
    presented = authorization[len("Bearer "):].strip()
    if not presented or not secrets.compare_digest(presented, token):
        raise HTTPException(status_code=401, detail="Invalid API token.")
    return None
