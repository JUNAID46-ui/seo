"""Recognise responses that are not the real page.

A crawl must never report "missing title" or "missing H1" for a page the crawler never actually saw.
Two cases matter:
  * bot protection / firewall pages (Cloudflare, Imunify360, Sucuri, Imperva, Wordfence, Akamai, DDoS-Guard)
  * JavaScript application shells whose content only exists after scripts run

We detect and report protection pages. We do not try to get around them: the site owner should
allowlist the crawler instead.
"""
import re

# (vendor, pattern in HTML) - checked case-insensitively on the first 60 KB
MARKERS = [
    ("Cloudflare", r"challenges\.cloudflare\.com|cf-chl-|cf_chl_opt|<title>\s*just a moment|attention required!\s*\|\s*cloudflare|cf-browser-verification"),
    ("Imunify360", r"imunify360|bot-protection.*imunify|imunify.*bot-protection"),
    ("Sucuri", r"sucuri website firewall|sucuri\.net/privacy-policy|cloudproxy@sucuri"),
    ("Imperva / Incapsula", r"incapsula incident|_incapsula_resource|imperva"),
    ("Wordfence", r"wordfence|your access to this site has been limited"),
    ("DDoS-Guard", r"ddos-guard"),
    ("Akamai", r"reference&#32;&#35;\d+\.|access denied.{0,200}edgesuite"),
    ("CAPTCHA", r"g-recaptcha|hcaptcha\.com|turnstile|captcha-delivery|px-captcha"),
]


# A page with at least this many words of visible text is real content, not a
# challenge shell. Same floor as is_thin() below (word_count < 60).
_MIN_REAL_WORDS = 60


def _visible_word_count(html: str) -> int:
    """Words of visible text in the page (tags, scripts and styles stripped)."""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html or "", flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return len(text.split())


def detect_block(status: int, headers, html: str) -> dict | None:
    """Return {'vendor', 'reason'} when the response is a protection or denial page, else None."""
    h = {k.lower(): v for k, v in (headers or {}).items()}
    head = (html or "")[:60000].lower()
    if h.get("cf-mitigated", "").lower() == "challenge":
        return {"vendor": "Cloudflare", "reason": "Cloudflare served a challenge page (cf-mitigated: challenge)"}
    for vendor, pattern in MARKERS:
        if re.search(pattern, head, re.I | re.S):
            # A CAPTCHA widget alone is not a block: real pages embed reCAPTCHA /
            # Turnstile in forms. Only a thin challenge page (almost no visible
            # text) or a non-200 response counts as a block.
            if vendor == "CAPTCHA" and status == 200 and _visible_word_count(head) >= _MIN_REAL_WORDS:
                continue
            return {"vendor": vendor, "reason": f"{vendor} protection page (HTTP {status})"}
    server = h.get("server", "").lower()
    if status in (401, 403, 406, 429, 503) and len(head) < 30000:
        who = "Cloudflare" if "cloudflare" in server else "Akamai" if "akamai" in server else "the server"
        return {"vendor": who if who != "the server" else "Server / firewall", "reason": f"{who} refused the request with HTTP {status}"}
    return None


def is_thin(parsed: dict, internal_links: int) -> bool:
    """A page that looks like an empty application shell rather than real content."""
    tech = parsed.get("tech") or {}
    return bool(tech.get("empty_root")) or (parsed.get("word_count", 0) < 60 and internal_links < 3) or (not parsed.get("title") and internal_links < 3)
