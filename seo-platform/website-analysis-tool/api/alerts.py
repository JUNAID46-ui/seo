"""Alerts after a crawl: email (SMTP) and WhatsApp (Twilio or Meta Cloud API).

after_crawl(crawl_id) compares the finished crawl with the previous
finished crawl of the same site and sends one message when

* the health score dropped by at least ``alert_health_drop`` points, or
* ``alert_on_new_errors`` is on and URLs now return 4xx/5xx that did not
  before.

Every attempt (sent or failed) is written to alert_logs, so the dashboard
can show what went out and why something did not. Senders never raise:
an alert problem must never fail a crawl.
"""
from __future__ import annotations

import smtplib
from email.message import EmailMessage

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.appsettings import effective
from db.models import INTERNAL_PAGE_SOURCES, AlertLog, Crawl, Issue, Page, Site

TIMEOUT = 20


def _split(v: str) -> list[str]:
    return [x.strip() for x in str(v or "").replace(";", ",").split(",") if x.strip()]


# ---------------------------------------------------------------- senders

def send_email(subject: str, text: str, to: list[str] | None = None, smtp_factory=None) -> tuple[bool, str | None]:
    host = effective("smtp_host")
    to = to or _split(effective("alert_emails"))
    if not host or not to:
        return False, "Email is not set up (SMTP host and alert emails are needed)."
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = effective("smtp_from") or effective("smtp_user") or "alerts@localhost"
    msg["To"] = ", ".join(to)
    msg.set_content(text)
    try:
        factory = smtp_factory or smtplib.SMTP
        with factory(host, int(effective("smtp_port") or 587), timeout=TIMEOUT) as smtp:
            if effective("smtp_tls"):
                smtp.starttls()
            if effective("smtp_user"):
                smtp.login(effective("smtp_user"), effective("smtp_password") or "")
            smtp.send_message(msg)
        return True, None
    except Exception as e:  # noqa: BLE001
        return False, f"Email failed: {type(e).__name__}: {str(e)[:200]}"


def send_whatsapp(text: str, to: list[str] | None = None, post=None) -> tuple[bool, str | None]:
    provider = effective("whatsapp_provider")
    to = to or _split(effective("whatsapp_to"))
    token = effective("whatsapp_token")
    if provider in (None, "", "none"):
        return False, "WhatsApp is not set up."
    if not to or not token:
        return False, "WhatsApp needs a token and at least one number to alert."
    post = post or httpx.post
    errors = []
    for number in to:
        number = number if number.startswith("+") else "+" + number.lstrip("0")
        try:
            if provider == "twilio":
                sid = effective("twilio_account_sid")
                sender = effective("whatsapp_from")
                if not sid or not sender:
                    return False, "Twilio needs the account SID and the WhatsApp sender number."
                r = post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                         data={"From": f"whatsapp:{sender}", "To": f"whatsapp:{number}", "Body": text[:1500]},
                         auth=(sid, token), timeout=TIMEOUT)
            else:  # meta
                phone_id = effective("whatsapp_phone_id")
                if not phone_id:
                    return False, "Meta WhatsApp needs the phone number ID."
                r = post(f"https://graph.facebook.com/v21.0/{phone_id}/messages",
                         json={"messaging_product": "whatsapp", "to": number.lstrip("+"), "type": "text",
                               "text": {"body": text[:4000]}},
                         headers={"Authorization": f"Bearer {token}"}, timeout=TIMEOUT)
            if r.status_code >= 400:
                try:
                    detail = r.json()
                    detail = detail.get("message") or (detail.get("error") or {}).get("message") or str(detail)
                except Exception:  # noqa: BLE001
                    detail = r.text
                errors.append(f"{number}: HTTP {r.status_code} {str(detail)[:150]}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{number}: {type(e).__name__}")
    return (not errors), ("; ".join(errors) if errors else None)


def _log(s: Session, site_id, crawl_id, channel, ok, message, error):
    s.add(AlertLog(site_id=site_id, crawl_id=crawl_id, channel=channel, ok=ok, message=message[:4000], error=error))


def email_configured() -> bool:
    return bool(effective("smtp_host") and _split(effective("alert_emails")))


def whatsapp_configured() -> bool:
    return effective("whatsapp_provider") not in (None, "", "none") and bool(effective("whatsapp_token")) and bool(_split(effective("whatsapp_to")))


def send_all(s: Session, subject: str, text: str, site_id=None, crawl_id=None, post=None, smtp_factory=None) -> list[dict]:
    """Send on every configured channel; log each attempt."""
    out = []
    channels = (("email", email_configured, lambda: send_email(subject, text, smtp_factory=smtp_factory)),
                ("whatsapp", whatsapp_configured, lambda: send_whatsapp(f"{subject}\n\n{text}", post=post)))
    for channel, configured, fn in channels:
        if not configured():
            out.append({"channel": channel, "ok": False, "configured": False, "error": None})
            continue
        ok, err = fn()
        _log(s, site_id, crawl_id, channel, ok, text, err)
        out.append({"channel": channel, "ok": ok, "configured": True, "error": err})
    s.commit()
    return out


# ---------------------------------------------------------------- after a crawl

def _errors(s: Session, crawl_id: int) -> set[str]:
    return set(s.scalars(select(Page.url).where(Page.crawl_id == crawl_id, Page.source.in_(INTERNAL_PAGE_SOURCES),
                                                (Page.status >= 400) | (Page.status == 0))))


def build_alert(s: Session, crawl_id: int) -> tuple[str, str] | None:
    """(subject, text) when this crawl is worth an alert, else None."""
    c = s.get(Crawl, crawl_id)
    if not c or c.status != "done":
        return None
    prev = s.scalar(select(Crawl).where(Crawl.site_id == c.site_id, Crawl.status == "done", Crawl.id < c.id)
                    .order_by(Crawl.id.desc()).limit(1))
    if not prev:
        return None
    site = s.get(Site, c.site_id)
    h_now, h_before = (c.stats or {}).get("health"), (prev.stats or {}).get("health")
    reasons = []
    drop_at = int(effective("alert_health_drop") or 0)
    if h_now is not None and h_before is not None and drop_at > 0 and h_before - h_now >= drop_at:
        reasons.append(f"Health score dropped from {h_before} to {h_now}.")
    new_errors = sorted(_errors(s, c.id) - _errors(s, prev.id))
    if effective("alert_on_new_errors") and new_errors:
        lines = "\n".join(f"- {u}" for u in new_errors[:10])
        more = f"\n...and {len(new_errors) - 10} more" if len(new_errors) > 10 else ""
        reasons.append(f"{len(new_errors)} URL{'s' if len(new_errors) != 1 else ''} now return an error:\n{lines}{more}")
    if not reasons:
        return None
    old_keys = set(s.scalars(select(Issue.key).where(Issue.crawl_id == prev.id)))
    new_issues = [t for k, t in s.execute(select(Issue.key, Issue.title).where(Issue.crawl_id == c.id)) if k not in old_keys]
    if new_issues:
        reasons.append("New problems:\n" + "\n".join(f"- {t}" for t in new_issues[:8]))
    subject = f"SEO alert: {site.domain} (crawl #{c.id})"
    text = "\n\n".join(reasons) + f"\n\nCompared with crawl #{prev.id}. Open the dashboard for details."
    return subject, text


def after_crawl(s: Session, crawl_id: int, post=None, smtp_factory=None) -> list[dict]:
    try:
        built = build_alert(s, crawl_id)
        if not built:
            return []
        c = s.get(Crawl, crawl_id)
        return send_all(s, *built, site_id=c.site_id, crawl_id=crawl_id, post=post, smtp_factory=smtp_factory)
    except Exception:  # noqa: BLE001  an alert must never fail the crawl
        s.rollback()
        return []
