"""Accessibility checks (P2-14).

Before this module the audit had no accessibility coverage beyond two
on-page checks owned elsewhere: missing image alt text (img-alt) and
skipped heading levels (heading-skip). This module adds the cheap
static checks the backlog asked for — the ones that need no rendering
and no browser session:

- missing / invalid lang attribute: a screen reader guesses the
  pronunciation language from <html lang>. The crawler already
  records it (Page.lang, crawler/parse.py); nothing here checks it.
- form inputs with no associated label: a screen reader announces an
  unlabeled field as just "edit text", so the visitor cannot tell
  what to type. Recorded per form in res["forms_detail"][].unlabeled
  (crawler/extract.py); a placeholder alone never counts as a label.
- buttons with no accessible name: an icon-only button with no text
  and no aria-label is announced as just "button". Recorded per page
  in res["unnamed_buttons"] (crawler/extract.py).

Out of scope, deliberately: colour contrast (needs rendered colours,
not static HTML) and keyboard focus / traps (needs a browser session).
Old crawls predate the new res keys, so a page without them stays
quiet instead of false-positiveing.
"""
import re

from checks.context import Ctx

# BCP 47, primary subtag only with an optional region: en, en-US, zh-Hant.
# A full language registry is not worth carrying — a tag that does not
# even look like one ("english", "en_US", "xx-YY-ZZ") is the failure.
LANG_RX = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")


def _lang_problem(lang) -> str | None:
    if not (lang or "").strip():
        return "no lang attribute"
    if not LANG_RX.match((lang or "").strip()):
        return f"invalid lang {lang.strip()!r}"
    return None


def run(c: Ctx):
    # ---------- lang ----------
    bad_lang, missing_lang = [], []
    for p in c.html:
        why = _lang_problem(p.get("lang"))
        if not why:
            continue
        (missing_lang if why == "no lang attribute" else bad_lang).append(p["url"])
    if missing_lang or bad_lang:
        pages = missing_lang + bad_lang
        c.add(key="a11y-lang", module="Accessibility",
              title=f"{len(pages)} page{'s' if len(pages) > 1 else ''} missing a valid lang attribute",
              impact=1, effort=1,
              detail="A screen reader uses the lang attribute on <html> to pick the right pronunciation and voice. Without it the reader guesses — often wrongly — and a malformed value (for example \"english\" instead of \"en\") is ignored the same way. It costs one attribute on the shared template.",
              fix="Add lang=\"en\" (or the site's language, e.g. lang=\"en-GB\") to the <html> tag on every template.",
              pages=pages, evidence={"pages missing lang": missing_lang[:20], "pages with an invalid lang": bad_lang[:20]})

    # ---------- form labels + button names (both read res) ----------
    label_rows, button_rows = [], []
    for p in c.html:
        res = p.get("res") or {}
        detail = res.get("forms_detail")
        if detail is not None:
            unlabeled = []
            for f in detail:
                for u in f.get("unlabeled") or []:
                    unlabeled.append(f"{f.get('action') or '(no action)'}: {u}")
            if unlabeled:
                label_rows.append({"Page": p["url"], "Unlabelled fields": "; ".join(unlabeled[:5]),
                                   "Count": len(unlabeled)})
        unnamed = res.get("unnamed_buttons")
        if unnamed:
            button_rows.append({"Page": p["url"], "Buttons": "; ".join(unnamed[:5]), "Count": len(unnamed)})
    if label_rows:
        c.add(key="a11y-form-labels", module="Accessibility",
              title=f"Form fields with no label on {len(label_rows)} page{'s' if len(label_rows) > 1 else ''}",
              impact=2, effort=1,
              detail="A screen reader announces an unlabelled field as just \"edit text\" or \"checkbox\", so the visitor cannot tell what to type — and a sighted visitor who clicks the text next to the field gets no focus. A placeholder is not a label: it disappears as soon as anyone types. Every field below has no <label>, no wrapping label, and no aria-label, aria-labelledby or title.",
              fix="Give every input, select and textarea a <label for=\"id\">, wrap it in a <label>, or add an aria-label. Search boxes and newsletter fields in the header and footer count too.",
              pages=[r["Page"] for r in label_rows], evidence={"fields": label_rows})
    if button_rows:
        c.add(key="a11y-button-names", module="Accessibility",
              title=f"Buttons with no accessible name on {len(button_rows)} page{'s' if len(button_rows) > 1 else ''}",
              impact=2, effort=1,
              detail="An icon-only button with no text and no aria-label is announced to a screen reader as just \"button\" — the visitor has no idea what it does. The same applies to a submit or image input with no value or alt text.",
              fix="Put visible text in the button, or add an aria-label naming what it does (for example aria-label=\"Search\" or aria-label=\"Close menu\"). For an image input, add alt text.",
              pages=[r["Page"] for r in button_rows], evidence={"buttons": button_rows})
