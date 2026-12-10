"""Google Search Console API with a service account.

Setup: create a service account in Google Cloud, enable the "Google Search Console API",
download the JSON key and add the service account email as a user on the GSC property.
"""
import json
import os
import time
from datetime import date, timedelta
from urllib.parse import quote

import httpx
from google.auth import crypt
from google.auth import jwt as gjwt

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
_token: dict = {}


def load_service_account(src: str | None) -> dict | None:
    if not src:
        return None
    src = src.strip()
    if not src:
        return None
    return json.loads(src if src.startswith("{") else open(os.path.expanduser(src)).read())


def _access_token(sa: dict) -> str:
    if _token.get("email") == sa["client_email"] and _token.get("exp", 0) > time.time() + 60:
        return _token["token"]
    now = int(time.time())
    signer = crypt.RSASigner.from_service_account_info(sa)
    assertion = gjwt.encode(signer, {"iss": sa["client_email"], "scope": SCOPE, "aud": "https://oauth2.googleapis.com/token", "iat": now, "exp": now + 3600})
    r = httpx.post("https://oauth2.googleapis.com/token", data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion}, timeout=30)
    d = r.json()
    if r.status_code != 200:
        raise RuntimeError(f"GSC auth failed: {d.get('error_description') or d.get('error')}")
    _token.update(email=sa["client_email"], token=d["access_token"], exp=time.time() + d["expires_in"])
    return d["access_token"]


def _call(sa: dict, url: str, body: dict | None = None) -> dict:
    h = {"authorization": f"Bearer {_access_token(sa)}"}
    r = httpx.post(url, json=body, headers=h, timeout=60) if body is not None else httpx.get(url, headers=h, timeout=60)
    d = r.json()
    if r.status_code != 200:
        raise RuntimeError(f"GSC {r.status_code}: {d.get('error', {}).get('message', 'error')}")
    return d


def match_property(sa: dict, domain: str) -> str | None:
    props = [s["siteUrl"] for s in _call(sa, "https://www.googleapis.com/webmasters/v3/sites").get("siteEntry", [])]
    for p in props:
        if p == f"sc-domain:{domain}":
            return p
    for p in props:
        bare = p.split("://", 1)[-1].removeprefix("www.").rstrip("/")
        if bare == domain:
            return p
    return None


def search_analytics(sa: dict, prop: str, days: int = 90) -> dict:
    end = date.today() - timedelta(days=3)
    start = end - timedelta(days=days)
    rows, start_row = [], 0
    while start_row < 100000:
        d = _call(sa, f"https://www.googleapis.com/webmasters/v3/sites/{quote(prop, safe='')}/searchAnalytics/query",
                  {"startDate": start.isoformat(), "endDate": end.isoformat(), "dimensions": ["page", "query"], "rowLimit": 25000, "startRow": start_row})
        batch = d.get("rows", [])
        rows += [{"page": r["keys"][0], "query": r["keys"][1], "clicks": r["clicks"], "impressions": r["impressions"], "ctr": r["ctr"], "position": r["position"]} for r in batch]
        if len(batch) < 25000:
            break
        start_row += 25000
    return {"start": start.isoformat(), "end": end.isoformat(), "rows": rows}


def inspect(sa: dict, prop: str, url: str) -> dict:
    """URL Inspection API. Quota is about 2,000 calls per day per property."""
    d = _call(sa, "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect", {"inspectionUrl": url, "siteUrl": prop})
    s = d.get("inspectionResult", {}).get("indexStatusResult", {})
    return {"url": url, "verdict": s.get("verdict"), "coverage_state": s.get("coverageState"), "indexing_state": s.get("indexingState"),
            "robots_txt_state": s.get("robotsTxtState"), "page_fetch_state": s.get("pageFetchState"),
            "google_canonical": s.get("googleCanonical"), "user_canonical": s.get("userCanonical"), "last_crawl_time": s.get("lastCrawlTime")}
