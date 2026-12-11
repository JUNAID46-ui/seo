"""Google Analytics 4 page views per page (GA4 Data API, runReport).

Uses the same Google service account as Search Console. Add the service
account's email as a Viewer on the GA4 property (Admin > Property access
management), and enter the numeric property ID on the site's Automation
view.
"""
from __future__ import annotations

import time

import httpx
from google.auth import crypt
from google.auth import jwt as gjwt

SCOPE = "https://www.googleapis.com/auth/analytics.readonly"
_token: dict = {}


def _access_token(sa: dict, post=None) -> str:
    if _token.get("email") == sa["client_email"] and _token.get("exp", 0) > time.time() + 60:
        return _token["token"]
    now = int(time.time())
    signer = crypt.RSASigner.from_service_account_info(sa)
    assertion = gjwt.encode(signer, {"iss": sa["client_email"], "scope": SCOPE, "aud": "https://oauth2.googleapis.com/token",
                                     "iat": now, "exp": now + 3600})
    r = (post or httpx.post)("https://oauth2.googleapis.com/token",
                             data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion}, timeout=30)
    d = r.json()
    if r.status_code != 200:
        raise RuntimeError(f"Google auth failed: {d.get('error_description') or d.get('error')}")
    _token.update(email=sa["client_email"], token=d["access_token"], exp=time.time() + d["expires_in"])
    return d["access_token"]


def page_views(sa: dict, property_id: str, origin: str, days: int = 28, post=None, token: str | None = None) -> list[dict]:
    """[{"url", "views", "sessions"}] for the last `days` days, busiest first."""
    token = token or _access_token(sa, post=post)
    body = {"dateRanges": [{"startDate": f"{days}daysAgo", "endDate": "yesterday"}],
            "dimensions": [{"name": "pagePath"}],
            "metrics": [{"name": "screenPageViews"}, {"name": "sessions"}],
            "orderBys": [{"metric": {"metricName": "screenPageViews"}, "desc": True}],
            "limit": 10000}
    r = (post or httpx.post)(f"https://analyticsdata.googleapis.com/v1beta/properties/{property_id}:runReport",
                             json=body, headers={"Authorization": f"Bearer {token}"}, timeout=60)
    d = r.json()
    if r.status_code != 200:
        msg = (d.get("error") or {}).get("message", "error")
        if r.status_code == 403:
            msg += " (add the service account email as a Viewer on this GA4 property)"
        raise RuntimeError(f"GA4 {r.status_code}: {msg}")
    out = []
    for row in d.get("rows", []):
        path = row["dimensionValues"][0]["value"] or "/"
        vals = row["metricValues"]
        out.append({"url": origin.rstrip("/") + (path if path.startswith("/") else "/" + path),
                    "views": int(float(vals[0]["value"] or 0)), "sessions": int(float(vals[1]["value"] or 0))})
    return out
