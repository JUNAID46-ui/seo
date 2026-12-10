"""Review spam candidates (B-N17, audit PB-16).

packboxes.co.uk's Custom Vape Boxes page carried 87 reviews, almost
all spam: generic praise, repeated text, no verified-purchase signal,
and outbound links to unrelated sites — even though the page says you
must be logged in to review. This check flags pages whose reviews
look like that, as CANDIDATES for a human to review, never as
confirmed spam: a small shop can legitimately have three short happy
reviews, and a detailed review is never spam on wording alone.

Signals, per page (a page needs at least 3 reviews to be judged):
- repeated text: the same normalised review text 3+ times, or 3+
  near-identical reviews (SimHash hamming <= 20; measured on real
  text: a one-word change scores 8-17, unrelated reviews ~30).
- generic praise: 3+ reviews of 8 words or fewer that are pure
  praise ("Great product!", "Excellent, fast delivery") and at
  least half the page's reviews are like that.
- author problems: 3+ reviews with no author, or a suspicious one
  (digits, an email or a link, a placeholder name such as admin /
  test / guest), and at least half the page's reviews are like that.
- outbound links: 2+ reviews whose text or body contains a link.

The review data comes from the crawler (crawler/extract.py reviews():
JSON-LD Review objects and schema.org microdata), stored in the
page's nap blob as nap["reviews"]. No migration was needed.
"""
import re

from checks.context import Ctx
from crawler.parse import WORD, hamming, simhash

MIN_REVIEWS = 3  # a page needs this many reviews before it is judged
DUP_CLUSTER_MIN = 3  # reviews in one repeated / near-identical cluster
SIMHASH_MAX_DISTANCE = 20  # hamming distance for "near-identical"
GENERIC_MAX_WORDS = 8  # a one-liner is this short
GENERIC_MIN = 3  # generic one-liners needed, and ...
GENERIC_MIN_SHARE = 0.5  # ... at least this share of the page's reviews
AUTHOR_MIN = 3  # reviews with an author problem needed, and ...
AUTHOR_MIN_SHARE = 0.5  # ... at least this share of the page's reviews
LINK_MIN = 2  # reviews carrying an outbound link

# Pure-praise words. On their own they prove nothing — a genuine
# "Great product!" exists — which is why the check also needs the
# review to be short and the page to be full of them.
GENERIC_PRAISE = re.compile(
    r"\b(great|excellent|amazing|awesome|fantastic|wonderful|perfect|love[sd]?|"
    r"highly recommend|very good|best|brilliant|superb|top quality|good quality|"
    r"fast delivery|quick delivery|five star|5 star|nice|good stuff|recommended)\b", re.I)

# Names no real customer signs with. "anonymous" is in the list: one
# anonymous review is normal, half a page of them is not.
SUSPICIOUS_AUTHORS = {"admin", "administrator", "test", "user", "guest",
                      "anonymous", "customer", "buyer", "reviewer", "unknown"}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _is_generic(r: dict) -> bool:
    text = r.get("text") or ""
    return len(WORD.findall(text)) <= GENERIC_MAX_WORDS and bool(GENERIC_PRAISE.search(text))


def _author_problem(author) -> str | None:
    """Why this author looks suspicious, or None when it looks fine."""
    a = (author or "").strip()
    if not a:
        return "no author"
    if len(a) <= 1:
        return "single-character author"
    if any(ch.isdigit() for ch in a):
        return "author name contains digits"
    if "@" in a or "http" in a.lower() or a.lower().endswith((".com", ".xyz", ".net", ".org", ".io")):
        return "author looks like an email or a link"
    if a.lower() in SUSPICIOUS_AUTHORS:
        return "generic author name"
    return None


def _clusters(reviews: list[dict]) -> list[list[int]]:
    """Groups of >= DUP_CLUSTER_MIN repeated / near-identical reviews.

    Exact match on normalised text catches case and punctuation
    differences ("Great product!" vs "great product"); SimHash on
    word 3-shingles catches a word swapped in an otherwise identical
    review. Union-find, so a chain of near-identical reviews is one
    cluster rather than many overlapping pairs.
    """
    n = len(reviews)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    norm = [_norm(r.get("text")) for r in reviews]
    hashes = [simhash(WORD.findall((r.get("text") or "").lower())) for r in reviews]
    for i in range(n):
        for j in range(i + 1, n):
            if norm[i] and norm[i] == norm[j]:
                union(i, j)
            elif hashes[i] and hashes[j] and hamming(hashes[i], hashes[j]) <= SIMHASH_MAX_DISTANCE:
                union(i, j)
    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return [g for g in groups.values() if len(g) >= DUP_CLUSTER_MIN]


def _page_signals(reviews: list[dict]) -> list[str]:
    """Spam signals on one page, as short evidence strings (empty = quiet)."""
    signals = []
    clusters = _clusters(reviews)
    for g in clusters:
        example = (reviews[g[0]].get("text") or "")[:80]
        signals.append(f"{len(g)} near-identical reviews (e.g. {example!r})")
    generic = [r for r in reviews if _is_generic(r)]
    if len(generic) >= GENERIC_MIN and len(generic) / len(reviews) >= GENERIC_MIN_SHARE:
        signals.append(f"{len(generic)} of {len(reviews)} reviews are generic one-line praise")
    bad_authors = [(r, _author_problem(r.get("author"))) for r in reviews]
    bad_authors = [(r, why) for r, why in bad_authors if why]
    if len(bad_authors) >= AUTHOR_MIN and len(bad_authors) / len(reviews) >= AUTHOR_MIN_SHARE:
        whys = sorted({why for _, why in bad_authors})
        signals.append(f"{len(bad_authors)} of {len(reviews)} reviews have an author problem ({'; '.join(whys)})")
    linked = [r for r in reviews if (r.get("links") or 0) >= 1]
    if len(linked) >= LINK_MIN:
        signals.append(f"{len(linked)} reviews contain an outbound link")
    return signals


def run(c: Ctx):
    rows, pages = [], []
    for p in c.html:
        reviews = (p.get("nap") or {}).get("reviews") or []
        if len(reviews) < MIN_REVIEWS:
            continue
        signals = _page_signals(reviews)
        if not signals:
            continue
        pages.append(p["url"])
        examples = sorted({(r.get("text") or "")[:80] for r in reviews if r.get("text")})[:3]
        rows.append({"Page": p["url"], "Reviews": len(reviews),
                     "Signals": "; ".join(signals), "Examples": "; ".join(examples)})
    if not rows:
        return
    c.add(key="review-spam", module="Content",
          title=f"Possible review spam on {len(rows)} page{'s' if len(rows) > 1 else ''}",
          impact=3, effort=2, confidence="Likely",
          detail="These pages carry reviews that look like spam: repeated or near-identical text, generic one-line praise, missing or suspicious author names, or links inside the review text. They are spam CANDIDATES for a human to check, not confirmed spam — read the examples before deleting anything. Spam reviews mislead buyers, and when the Product schema aggregateRating is built from them Google may show a star rating the business has not earned.",
          fix="Read the flagged reviews and delete the spam. Then stop more arriving: close product comments or require a verified purchase before a review is accepted, turn on moderation or a spam filter (for example Akismet on WordPress), and check the Product schema aggregateRating is not built from the spam reviews.",
          pages=pages, evidence={"reviews": rows})
