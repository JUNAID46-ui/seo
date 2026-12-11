"""Push approved on-page fixes to a WordPress site through its REST API.

Auth is a WordPress Application Password (Users > Profile > Application
Passwords, built into WordPress since 5.6), sent as HTTP Basic auth.

What can be pushed:

* title: the post/page title (core WordPress field). Note that an SEO
  plugin may print its own <title> from a template; the result says so.
* meta_description: written to the Yoast (``_yoast_wpseo_metadesc``) and
  Rank Math (``rank_math_description``) meta keys. WordPress silently
  ignores meta keys that a plugin has not exposed to the REST API, so the
  saved value is read back and the result says plainly when nothing was
  saved.
* schema: never pushed automatically. There is no standard WordPress
  field for it; the dashboard gives the JSON-LD to paste.
"""
from __future__ import annotations

from urllib.parse import urlsplit

import httpx

TIMEOUT = 30
META_KEYS = ("_yoast_wpseo_metadesc", "rank_math_description")


def _norm(u: str) -> str:
    p = urlsplit(u or "")
    return f"{p.netloc.lower().removeprefix('www.')}{p.path.rstrip('/') or '/'}"


class WordPress:
    def __init__(self, base_url: str, user: str, app_password: str, client: httpx.Client | None = None):
        self.base = base_url.rstrip("/")
        self.auth = (user, app_password.replace(" ", ""))
        self.client = client or httpx.Client(timeout=TIMEOUT, follow_redirects=True)

    def _get(self, path: str, **params):
        return self.client.get(f"{self.base}/wp-json{path}", params=params, auth=self.auth)

    def _post(self, path: str, body: dict):
        return self.client.post(f"{self.base}/wp-json{path}", json=body, auth=self.auth)

    def check(self) -> tuple[bool, str]:
        try:
            r = self._get("/wp/v2/users/me", context="edit")
        except httpx.HTTPError as e:
            return False, f"Could not reach {self.base}: {type(e).__name__}"
        if r.status_code == 200:
            return True, f"Connected as {r.json().get('name', 'user')}"
        if r.status_code in (401, 403):
            return False, "WordPress rejected the user name or application password."
        if r.status_code == 404:
            return False, "No WordPress REST API at this address (check the URL, or a plugin may block /wp-json)."
        return False, f"WordPress answered HTTP {r.status_code}"

    def find(self, url: str) -> tuple[str, dict] | None:
        """(type, item) for the page or post at this URL, or None."""
        path = urlsplit(url).path.strip("/")
        if not path:
            r = self._get("/wp/v2/settings")
            if r.status_code == 200 and r.json().get("show_on_front") == "page" and r.json().get("page_on_front"):
                pid = r.json()["page_on_front"]
                item = self._get(f"/wp/v2/pages/{pid}", context="edit")
                if item.status_code == 200:
                    return "pages", item.json()
            return None
        slug = path.rsplit("/", 1)[-1]
        for kind in ("pages", "posts"):
            r = self._get(f"/wp/v2/{kind}", slug=slug, context="edit", status="publish")
            if r.status_code != 200:
                continue
            for item in r.json():
                if _norm(item.get("link", "")) == _norm(url):
                    return kind, item
        return None

    def apply(self, url: str, kind: str, value: str) -> tuple[bool, str]:
        if kind == "schema":
            return False, "Schema is not pushed automatically. Copy the JSON-LD into your SEO plugin's schema box or a code snippet."
        try:
            found = self.find(url)
        except httpx.HTTPError as e:
            return False, f"Could not reach WordPress: {type(e).__name__}"
        if not found:
            return False, "This URL was not found as a WordPress page or post."
        wp_type, item = found
        if kind == "title":
            r = self._post(f"/wp/v2/{wp_type}/{item['id']}", {"title": value})
            if r.status_code >= 400:
                return False, f"WordPress refused the change (HTTP {r.status_code})."
            return True, "Title updated. If an SEO plugin sets its own SEO title, change it there too."
        if kind == "meta_description":
            r = self._post(f"/wp/v2/{wp_type}/{item['id']}", {"meta": {k: value for k in META_KEYS}})
            if r.status_code >= 400:
                return False, f"WordPress refused the change (HTTP {r.status_code})."
            saved = (r.json().get("meta") or {}) if r.headers.get("content-type", "").startswith("application/json") else {}
            if any(saved.get(k) == value for k in META_KEYS):
                return True, "Meta description saved."
            return False, ("WordPress accepted the request but saved no meta description: your SEO plugin does not "
                           "expose its field to the REST API. Paste it in the plugin's box on the page instead.")
        return False, f"Unknown fix type {kind}"
