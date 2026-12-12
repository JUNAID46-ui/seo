"""Functionality: forms a visitor can actually use — presence + action checks only.

A contact form that goes nowhere and a checkout that 404s are invisible
to a crawl that only counts <form> elements, so these checks read the
per-form facts the crawler already collects statically
(crawler/extract.py resources): each form's action URL, method, whether
it has a submit control, and how many of its inputs are required.

The consent checks (B-N21) read the extra per-form facts the crawler
collects the same way: textarea / email / phone fields, consent
checkboxes, privacy links inside the form, CAPTCHA / honeypot markers,
and file inputs with an accept attribute or a visible type/size note.

No form is ever submitted here. A real submission can create spam — an
enquiry, an order, a signup — so submitting needs an explicit opt-in
from the site owner and is out of scope for this round. The action-404
check only flags an action URL that the crawl itself already fetched
and saw return 4xx/5xx; an action URL the crawl never visited is never
fetched just for this check.
"""
import re
from urllib.parse import urlsplit

from checks.context import Ctx
from crawler.parse import bare_host
from scoring.priority import normalize_url

EVIDENCE_CAP = 30  # rows shown per issue, like the contact checks

# Words that mark a form as a quote / contact / enquiry form, matched
# against the form's id/class/name, its action URL, or the page path.
_QUOTE_CONTACT_RX = re.compile(r"quote|contact|enquir|callback", re.I)
_LOGIN_RX = re.compile(r"log.?in|sign.?in|signin|auth", re.I)
_SEARCH_RX = re.compile(r"search", re.I)


def _site_domain(c: Ctx) -> str:
    host = (c.site.domain or "").strip()
    if not host and c.site.start_url:
        host = urlsplit(c.site.start_url).hostname or ""
    return bare_host(host)


def _no_port(host: str) -> str:
    if host.startswith("["):  # IPv6 literal "[::1]:8080"
        return host.split("]")[0] + "]"
    h, sep, port = host.rpartition(":")
    return h if sep and port.isdigit() and ":" not in h else host


def _is_own(domain: str, site: str) -> bool:
    # Compare host names only: the site is stored as its netloc, so a site
    # crawled on a port ("shop.example:8080") must still own an action
    # URL on that host, whatever port the action names.
    domain, site = _no_port(bare_host(domain)), _no_port(site or "")
    return bool(domain) and (domain == site or (bool(site) and domain.endswith("." + site)))


def _action_host(action: str) -> str:
    """Host of an http(s) action URL, or "" when the action is not a URL."""
    try:
        u = urlsplit(action or "")
    except ValueError:
        return ""
    return bare_host(u.hostname) if u.scheme in ("http", "https") else ""


def _forms(c: Ctx):
    """(page url, form dict) for every form with collected detail.

    Pages crawled before forms_detail existed only carry the "forms"
    count, so they are skipped silently — no detail, no finding.
    """
    for p in c.html:
        for f in ((p.get("res") or {}).get("forms_detail") or []):
            yield p["url"], f


def _form_without_action(c: Ctx):
    found = {}
    for url, f in _forms(c):
        action = (f.get("action") or "").strip()
        if not action:
            cause = "no action"
        elif action.lower().startswith("javascript:"):
            cause = "javascript: action"
        else:
            continue
        found.setdefault((cause, action), set()).add(url)
    if not found:
        return
    rows = [{"Page": u, "Action": a or "(missing)", "Problem": cause}
            for (cause, a), urls in sorted(found.items()) for u in sorted(urls)][:EVIDENCE_CAP]
    n = sum(len(urls) for urls in found.values())
    c.add(key="form-without-action", module="Functionality",
          title=f"{n} form{'s' if n > 1 else ''} ha{'ve' if n > 1 else 's'} no usable action URL",
          impact=3, effort=1,
          detail="A form with no action, or a javascript: action, has nowhere to send what the visitor typed. The submit button either does nothing or only works while that page's JavaScript happens to load.",
          fix="Give every form a real action URL on your own site that accepts the submission, or remove the form if it is leftover from a template.",
          pages=sorted({u for urls in found.values() for u in urls}),
          evidence={"forms": rows})


def _form_action_off_site(c: Ctx):
    site = _site_domain(c)
    found = {}
    for url, f in _forms(c):
        action = (f.get("action") or "").strip()
        host = _action_host(action)
        if not host or _is_own(host, site):
            continue
        found.setdefault(action, set()).add(url)
    if not found:
        return
    rows = [{"Page": u, "Action": a, "Goes to": _action_host(a)}
            for a, urls in sorted(found.items()) for u in sorted(urls)][:EVIDENCE_CAP]
    n = sum(len(urls) for urls in found.values())
    c.add(key="form-action-off-site", module="Functionality",
          title=f"{n} form{'s' if n > 1 else ''} submit{'s' if n == 1 else ''} to another site",
          impact=2, effort=1,
          detail="These forms send visitor data to a different domain. That is normal for a third-party form or payment service (Typeform, Jotform, Stripe), but it is also how a copied template quietly sends enquiries to someone else's endpoint.",
          fix="Check each action below is a form or payment service you actually use. If it is, leave it; if it is a leftover from a template or a supplier, point the form at your own endpoint.",
          pages=sorted({u for urls in found.values() for u in urls}),
          evidence={"forms": rows})


def _form_without_submit(c: Ctx):
    rows = []
    for url, f in _forms(c):
        if f.get("submit"):
            continue
        rows.append({"Page": url, "Action": (f.get("action") or "").strip() or "(missing)",
                     "Inputs": f.get("inputs", 0), "Required inputs": f.get("required", 0)})
    if not rows:
        return
    n = len(rows)
    rows = rows[:EVIDENCE_CAP]
    c.add(key="form-without-submit", module="Functionality",
          title=f"{n} form{'s' if n > 1 else ''} ha{'ve' if n > 1 else 's'} no submit button",
          impact=3, effort=1, confidence="Likely",
          detail="These forms have no submit button or submit input, so a visitor has nothing to click to send the form. Some submit by pressing Enter in a text field or through JavaScript, which a static check cannot see — check the form in a browser before changing it.",
          fix="Add a submit button to each form below, or confirm in a browser that it submits another way (Enter key or JavaScript) and leave it.",
          pages=sorted({r["Page"] for r in rows}),
          evidence={"forms": rows})


def _form_action_404(c: Ctx):
    """An action URL the crawl itself fetched and saw fail.

    Only the crawled set is consulted (ctx.by_url, trailing-slash
    insensitive): an action URL the crawl never visited is never fetched
    just for this check, so nothing here makes a request.
    """
    by_url = {normalize_url(u): p for u, p in c.by_url.items()}
    found = {}
    for url, f in _forms(c):
        action = (f.get("action") or "").strip()
        if not _action_host(action):
            continue
        target = by_url.get(normalize_url(action))
        if not target:
            continue
        status = target.get("status")
        if not status or status < 400:
            continue
        found.setdefault((action, status), set()).add(url)
    if not found:
        return
    rows = [{"Page": u, "Action": a, "Action returns": st}
            for (a, st), urls in sorted(found.items()) for u in sorted(urls)][:EVIDENCE_CAP]
    n = sum(len(urls) for urls in found.values())
    c.add(key="form-action-404", module="Functionality",
          title=f"{n} form{'s' if n > 1 else ''} submit{'s' if n == 1 else ''} to a URL that returns an error",
          impact=3, effort=1,
          detail="The URL these forms submit to was crawled and returned an error, so every submission fails. The visitor sees an error page (or nothing) and the enquiry is lost.",
          fix="Point each form below at the endpoint that actually accepts it, or fix the endpoint so it returns 200. Then submit the form once yourself to confirm it works.",
          pages=sorted({u for urls in found.values() for u in urls}),
          evidence={"forms": rows})


def _form_kind(f: dict, page_url: str) -> str:
    """login | search | quote-contact | other, from static form facts only.

    A login form is recognised first — it also asks for an email — then
    a search form. What is left counts as a quote/contact form when it
    has a textarea, an email/phone field, or a quote/contact word in the
    form's id/class/name, its action URL, or the page path. Anything
    else is "other" (a form with only generic text fields and no
    quote/contact marker) and stays quiet: the consent checks only judge
    forms that ask a visitor for personal details or a message.
    """
    ident = (f.get("ident") or "").lower()
    action = (f.get("action") or "").lower()
    path = urlsplit(page_url).path.lower()
    if f.get("has_password") or _LOGIN_RX.search(ident) or _LOGIN_RX.search(action):
        return "login"
    if f.get("has_search_input") or _SEARCH_RX.search(ident) or _SEARCH_RX.search(action):
        return "search"
    if (f.get("has_textarea") or f.get("has_email_phone")
            or _QUOTE_CONTACT_RX.search(ident) or _QUOTE_CONTACT_RX.search(action)
            or _QUOTE_CONTACT_RX.search(path)):
        return "quote-contact"
    return "other"


def _quote_contact_forms(c: Ctx):
    """(page url, form dict) for quote/contact forms with consent facts.

    Forms from crawls before the consent facts existed carry no
    "has_consent" key and are skipped silently — no facts, no finding,
    same as pages without forms_detail.
    """
    for url, f in _forms(c):
        if "has_consent" not in f:
            continue
        if _form_kind(f, url) == "quote-contact":
            yield url, f


def _form_no_consent(c: Ctx):
    rows = []
    for url, f in _quote_contact_forms(c):
        if f.get("has_consent") or f.get("has_privacy_link"):
            continue
        rows.append({"Page": url, "Action": (f.get("action") or "").strip() or "(missing)",
                     "Missing": "consent checkbox and privacy-policy link"})
    if not rows:
        return
    n = len(rows)
    rows = rows[:EVIDENCE_CAP]
    c.add(key="form-no-consent", module="Functionality",
          title=f"{n} quote/contact form{'s' if n > 1 else ''} ask{'s' if n == 1 else ''} for personal details with no consent checkbox or privacy-policy link",
          impact=3, effort=1,
          detail="These forms collect a name, email, phone number or message but show no consent checkbox and no privacy-policy link, so a visitor cannot see what happens to their details before sending them. That is the finding from the packboxes.co.uk audit: quote and contact forms with no visible consent step.",
          fix="Add a consent checkbox the visitor must tick (for example 'I agree to the privacy policy') and link it to your privacy policy, or put a privacy-policy link directly under the submit button.",
          pages=sorted({r["Page"] for r in rows}),
          evidence={"forms": rows})


def _form_no_spam_protection(c: Ctx):
    rows = []
    for url, f in _quote_contact_forms(c):
        if f.get("has_captcha") or f.get("has_honeypot"):
            continue
        rows.append({"Page": url, "Action": (f.get("action") or "").strip() or "(missing)",
                     "Missing": "CAPTCHA or honeypot field"})
    if not rows:
        return
    n = len(rows)
    rows = rows[:EVIDENCE_CAP]
    c.add(key="form-no-spam-protection", module="Functionality",
          title=f"{n} quote/contact form{'s' if n > 1 else ''} ha{'ve' if n > 1 else 's'} no CAPTCHA or honeypot, so bots can submit them",
          impact=2, effort=1,
          detail="These forms have no CAPTCHA, honeypot field or other bot check visible in the HTML, so an automated script can submit them repeatedly and flood the inbox with spam enquiries. A CAPTCHA that only loads once the visitor starts typing would not be seen by this static check — confirm in a browser before changing anything.",
          fix="Add a CAPTCHA (reCAPTCHA, hCaptcha or Turnstile) or a honeypot field to each form below. A honeypot is invisible to visitors and needs no extra step from them.",
          pages=sorted({r["Page"] for r in rows}),
          evidence={"forms": rows})


def _form_upload_no_validation(c: Ctx):
    rows = []
    for url, f in _forms(c):
        if "has_file" not in f:
            continue
        if not f.get("has_file"):
            continue
        if f.get("file_has_accept") or f.get("file_has_note"):
            continue
        rows.append({"Page": url, "Action": (f.get("action") or "").strip() or "(missing)",
                     "Missing": "accept attribute or file-type/size note"})
    if not rows:
        return
    n = len(rows)
    rows = rows[:EVIDENCE_CAP]
    c.add(key="form-upload-no-validation", module="Functionality",
          title=f"{n} form{'s' if n > 1 else ''} accept{'s' if n == 1 else ''} file uploads with no visible file-type or size limit",
          impact=2, effort=1,
          detail="These forms let a visitor attach a file but show no accept attribute and no note about which file types or sizes are allowed, so visitors guess — and upload a format the site cannot use, or a file far larger than the server accepts. That is the finding from the packboxes.co.uk audit: file uploads without visible validation.",
          fix="Add an accept attribute to each file input (for example accept=\".pdf,.jpg,.png\") and a short note next to it, such as 'PDF or JPG only, max 10MB'.",
          pages=sorted({r["Page"] for r in rows}),
          evidence={"forms": rows})


def run(c: Ctx):
    """Each check is wrapped so one failing never stops the others."""
    for step in (_form_without_action, _form_action_off_site, _form_without_submit, _form_action_404,
                 _form_no_consent, _form_no_spam_protection, _form_upload_no_validation):
        try:
            step(c)
        except Exception:  # noqa: BLE001 - a functionality check must never break the audit
            continue
