"""Issue-key linkage coverage (round 42).

The round-42 (a) free-string sweep found that issue keys are
identifiers read by exact string match: a key renamed in a check but
not in scoring/root_cause.py silently unlinks a cause (the PDF
"unexplained" list grows), and a key mapped in root_cause.py but
never written by any check is dead. This file is the durable guard.

How it works, and what it does NOT do:

  * The written set is derived from the check modules themselves
    (every ``key="..."`` in checks/ and pipeline.py, plus the dynamic
    families expanded from their own source data: schema PAGE_TYPES
    labels, nap_consistency titles, the version-mismatch-* prefix).
    It is NOT a copy of a list pasted into this test.
  * The mapped set is derived from scoring/root_cause.py itself:
    the targeted extraction of has() args, issue_keys lists, the
    template_gaps element dict and the key-gathering comprehensions,
    PLUS (round 48) a pattern-independent literal scan — every
    hyphenated string literal anywhere in the file. A key read
    through a pattern the targeted extractor never heard of still
    leaves a literal behind, so a dead mapping can no longer hide
    behind a new referencing pattern. Cause keys (the key= argument
    of Engine.add) and the classified NON_KEY_LITERALS are removed
    from the scan, so it reports only issue-key reads.
  * Residual blind spots of the literal scan (round 48, honest): a
    single-word key (today only cannibalization, deliberately
    unmapped) has no hyphen, so the scan cannot tell it from
    ordinary words like "title" or "pages" — those stay covered
    only by the targeted patterns. And a key string that exactly
    equals a cause key, read only through a pattern the targeted
    extractor does not know, is subtracted with the cause keys;
    today only sitewide-noindex collides, and it is a written key,
    so it cannot be dead.
  * EXPECTED_UNMAPPED is the audit verdict record (round 42): the
    written keys with deliberately no cause. A new check key fails
    test_every_written_key_is_mapped_or_deliberately_unmapped until
    someone classifies it — add a mapping, or add it here with a
    reason. A renamed key fails the same way on both sides.
  * This pins linkage at the key-string level only. Whether a cause
    actually fires on real evidence is covered behaviourally by
    test_root_cause_round19.py, test_root_cause_exposed_files.py and
    test_root_cause_round42.py; this file does not pretend otherwise.
  * The digest highlight sets (api/ai_review.py CONTACT_KEYS /
    FOOTER_KEYS) and the chat key lists are pinned against the cause
    key sets they mirror, so the B-N44 class of drift (a key added
    to a cause but not to the digest, or vice versa) fails here too.

No imports of production code: every set is read out of the source
tree with ast / regex, so the test reads what ships. Run: pytest -q
"""
import ast
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ROOT = Path(__file__).resolve().parent.parent
KEY_RE = re.compile(r"""key\s*=\s*["']([^"']+)["']""")
HYPHENATED = re.compile(r"^[a-z][a-z0-9-]+$")
# A string that looks like an issue key: lowercase, and hyphenated
# (at least one hyphen). Single-word literals are excluded by design:
# the scan cannot tell a single-word key from ordinary words like
# "title" or "pages" (see _key_like_refs).
KEY_LIKE = re.compile(r"^[a-z][a-z0-9-]*-[a-z0-9-]+$")

# Round-42 audit verdicts: written keys with deliberately no root
# cause. Rule applied per key: a cause exists only where several
# symptoms share one evidenced underlying fix, or where one issue's
# own fix does not already state the cause. The keys below fail that
# bar in one of these ways:
#   * standalone page-level finding whose issue already carries the
#     root-cause-level fix (most of the list: thin-content, server
#     -errors, soft-404, sitemap-missing, review-spam, the form /
#     a11y / heading / title / schema singletons, ...). Grouping
#     them would invent a shared cause the evidence does not support:
#     five server errors on five URLs need not share a cause.
#   * Google-side observation with no site-side cause to group
#     (gsc-canonical, gsc-not-indexed, traffic-nonindexable,
#     cannibalization).
#   * opportunity / informational by design: striking-distance is
#     module "Opportunity" and reports/pdf.py already excludes
#     opportunities from the "unexplained" list.
#   * near-misses considered this round and deliberately NOT mapped:
#     canonical-to-bad / links-to-noncanonical (per-page canonical
#     failures with no template grouping in the issue to fold into);
#     external-broken (fix differs from broken-internal: update or
#     remove someone else's link, not fix your own page);
#     branch-no-location-page / nap-not-on-google (standalone local
#     findings, fix is self-contained); schema-none-sitewide
#     (no template grouping in the issue, unlike the per-template
#     schema gaps template_gaps already covers).
# A key added here must carry its reason in the coordinator's audit
# table; this list is the machine-readable half of that table.
EXPECTED_UNMAPPED = sorted([
    "a11y-button-names", "a11y-form-labels", "a11y-lang", "ai-bots-blocked",
    "alt-quality", "areas-served-mismatch", "bot-protection",
    "branch-no-location-page", "brand-inconsistent", "cannibalization",
    "canonical-to-bad", "city-name-typo", "content-leak",
    "conversion-external-link", "copy-paste-contamination", "crawl-coverage",
    "cwv-lab-poor", "duplicate-slug-set", "empty-anchors", "entity-sameas",
    "external-broken", "feed-url-waste", "form-action-404",
    "form-action-off-site", "form-no-consent", "form-no-spam-protection",
    "form-upload-no-validation", "form-without-action", "form-without-submit",
    "generic-anchors", "gsc-canonical", "gsc-not-indexed", "h1-multiple",
    "h1-position", "h2-repeated", "heading-before-h1", "heading-in-chrome",
    "heading-skip", "heavy-js-css", "host-variants", "hreflang-return",
    "image-filename-wrong-city", "image-repeated", "intermittent-errors",
    "internal-nofollow", "js-console-errors", "js-failed-requests",
    "junk-indexed", "keyword-stuffed-slug", "lab-slow", "legal-brand-mismatch",
    "legal-placeholder", "links-to-duplicate-urls", "links-to-noncanonical",
    "llms-txt", "maps-embed", "mixed-content", "mobile-mismatch",
    "nap-address", "nap-hours", "nap-not-on-google", "nap-phones",
    "nap-zip-lists", "noindex-linked", "off-market-content",
    "og-image-quality", "og-missing", "og-type-article", "outdated-library",
    "page-id-links", "parameter-urls", "placeholder-content",
    "product-price-bad", "recaptcha-everywhere",
    "render-blocking-resources", "repeated-content-block", "review-spam",
    "robots-blocks", "robots-blocks-assets", "robots-blocks-sitemap",
    "robots-sitemap-broken", "same-topic-cluster", "schema-faqpage",
    "schema-home", "schema-howto", "schema-invalid",
    "schema-localbusiness-incomplete", "schema-none-sitewide",
    "schema-review", "security-headers", "security-headers-pages",
    "server-errors", "server-errors-unchecked", "server-versions",
    "shared-booking-id", "sitemap-missing", "sitemap-non-html", "soft-404",
    "striking-distance", "tag-archive-bloat", "tag-page-cannibalisation",
    "template-demo-content", "thin-content", "thin-homepage",
    "third-party-bloat", "third-party-heavy", "title-long", "title-missing",
    "title-short", "traffic-nonindexable", "url-format",
    "url-pattern-inconsistency", "url-year", "version-exposure",
    "wrong-service-page",
])

# Open families a static scan cannot enumerate: the key is built from
# a runtime value, so the test checks the prefix is still written by
# a check and treats every key with that prefix as deliberately
# unmapped (a version-mismatch key per plugin has no shared cause:
# each plugin version pair is its own stale-cache finding).
DYNAMIC_PREFIXES = ("version-mismatch-",)

# Hyphenated string literals in scoring/root_cause.py that are not
# issue keys at all, so the pattern-independent literal scan must
# ignore them. A new one fails test_literal_scan_precision until it is
# classified here with a reason, and a stale one fails
# test_non_key_literals_are_current.
NON_KEY_LITERALS = {
    # Variant-class label returned by _variant_class() and used as a
    # redirect-group key in redirects(), not an issue key.
    "moved-sitewide",
}


def _parse(path):
    return ast.parse((ROOT / path).read_text())


def _string_constants(tree):
    return {n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _written_keys():
    """Issue keys written by checks (checks/ + the pipeline writers)."""
    written = set()
    for path in list((ROOT / "checks").rglob("*.py")) + [ROOT / "pipeline.py"]:
        written |= set(KEY_RE.findall(path.read_text()))
    # Dynamic families, expanded from their own source data, not
    # pasted in: schema-{label} from checks/schema.py PAGE_TYPES
    # ("Article or BlogPosting" -> schema-article, ...).
    schema = _parse("checks/schema/__init__.py")
    for node in ast.walk(schema):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "PAGE_TYPES":
            for elt in node.value.elts:
                label = elt.elts[2].value
                written.add("schema-" + label.split()[0].lower())
    # nap-{field}-mismatch from the titles dict in _mismatch
    # (checks/nap_consistency.py).
    nap = _parse("checks/nap_consistency.py")
    for node in ast.walk(nap):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "titles":
            for k in node.value.keys:
                written.add(f"nap-{k.value}-mismatch")
    return written


def _targeted_refs(tree):
    """Issue keys root_cause.py reads, by the patterns in use there."""
    refs = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "has":
            if node.args and isinstance(node.args[0], ast.Constant):
                refs.add(node.args[0].value)
        if isinstance(node, ast.keyword) and node.arg == "issue_keys":
            refs |= {n.value for n in ast.walk(node.value)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "element":
            refs |= {k.value for k in node.value.keys
                     if isinstance(k, ast.Constant) and isinstance(k.value, str)}
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("ks", "keys"):
            refs |= {n.value for n in ast.walk(node.value)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str) and HYPHENATED.match(n.value)}
    # Key-gathering comprehensions: keys = [k for k in ("a", "b") ...].
    for node in ast.walk(tree):
        if isinstance(node, ast.ListComp) and node.generators:
            it = node.generators[0].iter
            if isinstance(it, ast.Tuple):
                refs |= {e.value for e in it.elts
                         if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    return refs


def _cause_keys(tree):
    """Cause keys: the key= argument of every Engine.add() call.

    A cause key is defined by the file's own convention — every cause
    is created through add(key=...) — so this set is derived from the
    file, not pasted in. It includes the literal parts of f-string
    cause keys (removed-section-, template-gap-), which are string
    constants inside the key= value.
    """
    keys = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add":
            for kw in node.keywords:
                if kw.arg == "key":
                    keys |= {n.value for n in ast.walk(kw.value)
                             if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    return keys


def _key_like_refs(tree):
    """Every hyphenated string literal in the file, pattern-free.

    Round-48 hardening of dead-mapping detection: instead of knowing
    every referencing pattern (has(), issue_keys=, subscripts, .get(),
    membership tests, set literals, ...), take every string constant
    that looks like an issue key — lowercase, hyphenated — anywhere in
    the file. A key read through any pattern at all leaves such a
    literal behind, so a dead mapping can no longer hide behind a
    referencing pattern this test has never seen. Only NON_KEY_LITERALS
    are removed here; cause keys are removed by the caller, so a key
    that doubles as a cause key stays visible to the scan.

    Blind spots, by construction: a single-word key (today only
    cannibalization, deliberately unmapped) has no hyphen, so the scan
    cannot tell it from ordinary words like "title" or "pages" — those
    stay covered only by _targeted_refs. And a key string that exactly
    equals a cause key, read only through a pattern the targeted
    extractor does not know, is subtracted with the cause keys; today
    only sitewide-noindex collides, and it is a written key, so it
    cannot be dead.
    """
    return {n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and KEY_LIKE.match(n.value)} - NON_KEY_LITERALS


def _cause_key_tuple(tree, method):
    """The ("a", "b") tuple a cause method gathers its keys from."""
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == method:
            for sub in ast.walk(node):
                if isinstance(sub, ast.ListComp) and sub.generators:
                    it = sub.generators[0].iter
                    if isinstance(it, ast.Tuple):
                        return {e.value for e in it.elts
                                if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    raise AssertionError(f"no key-gathering comprehension in {method}()")


def _named_set(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == name for t in node.targets):
            return {e.value for e in node.value.elts
                    if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    raise AssertionError(f"{name} not found")


def _chat_handler_keys(tree):
    """Keys the chat intent handlers look up, plus NAP_KEYS."""
    keys = _named_set(tree, "NAP_KEYS")
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_issues_by_keys":
            if len(node.args) >= 2 and isinstance(node.args[1], ast.Tuple):
                keys |= {e.value for e in node.args[1].elts
                         if isinstance(e, ast.Constant) and isinstance(e.value, str)}
        if isinstance(node, ast.FunctionDef) and node.name == "_answer_footer":
            for sub in ast.walk(node):
                if isinstance(sub, ast.Assign) and getattr(sub.targets[0], "id", "") == "keys":
                    keys |= {e.value for e in sub.value.elts
                             if isinstance(e, ast.Constant) and isinstance(e.value, str)}
                if isinstance(sub, ast.AugAssign) and getattr(sub.target, "id", "") == "keys":
                    keys |= {e.value for e in sub.value.elts
                             if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    return keys


def _phone_handler_keys(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_answer_phone":
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "_issues_by_keys":
                    return {e.value for e in sub.args[1].elts
                            if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    raise AssertionError("_answer_phone has no _issues_by_keys call")


def test_no_dead_mapping():
    """Every key root_cause.py reads must still be written by a check.

    The read set is the union of the targeted extractor and the
    pattern-independent literal scan (round 48): a dead mapping
    introduced through any referencing pattern at all is caught,
    because the scan sees the literal whatever pattern carries it.
    Cause keys are removed from the scan side only — a targeted ref
    that happens to equal a cause key is still checked.
    """
    tree = _parse("scoring/root_cause.py")
    read = _targeted_refs(tree) | (_key_like_refs(tree) - _cause_keys(tree))
    dead = read - _written_keys()
    assert not dead, f"root-cause mappings with no writer (dead): {sorted(dead)}"


# A dead mapping introduced through referencing patterns the round-42
# targeted extractor does not know: .get(), a membership test, and a
# set literal under a variable name it does not watch. The old
# extractor sees only the live key; the literal scan sees all three
# phantoms. This is the negative control for the round-48 hardening:
# it proves the old test would have passed silently on this module.
_FAKE_DEAD_MODULE = '''
class Engine:
    def check_a(self):
        if self.has("live-key"):
            pass
    def check_b(self):
        if self.issues.get("phantom-get-key"):
            pass
    def check_c(self):
        if "phantom-membership-key" in self.issues:
            pass
    def check_d(self):
        extra = {"phantom-set-key", "live-key"}
        return extra
'''


def test_literal_scan_catches_patterns_the_targeted_extractor_misses():
    """Negative control (round 48): the old extractor is blind here."""
    tree = ast.parse(_FAKE_DEAD_MODULE)
    written = {"live-key"}
    old_dead = _targeted_refs(tree) - written
    assert not old_dead, (
        "negative control is broken: the old extractor now sees a "
        f"phantom key, so this no longer proves the blind spot: {sorted(old_dead)}")
    new_dead = (_targeted_refs(tree) | (_key_like_refs(tree) - _cause_keys(tree))) - written
    assert new_dead == {"phantom-get-key", "phantom-membership-key", "phantom-set-key"}, (
        f"literal scan must catch all three phantom keys: {sorted(new_dead)}")


def test_literal_scan_sees_every_targeted_ref():
    """The scan subsumes the targeted extractor on hyphenated keys.

    If a hyphenated ref the targeted extractor finds is invisible to
    the scan, the scan has a hole wider than its documented blind
    spot (single-word keys, which have no hyphen to scan for).
    """
    tree = _parse("scoring/root_cause.py")
    missed = _targeted_refs(tree) - _key_like_refs(tree)
    non_single = sorted(k for k in missed if "-" in k)
    assert not non_single, (
        f"literal scan missed hyphenated refs the targeted extractor "
        f"finds: {non_single}")


def test_literal_scan_precision():
    """Every hyphenated literal the scan finds is a targeted ref or a cause key.

    The scan is pattern-free, so it also sees cause keys and any other
    hyphenated literal in the file. Cause keys are classified by
    _cause_keys; anything left over is either a dead mapping read
    through a pattern the targeted extractor does not know, or a new
    non-key literal that belongs in NON_KEY_LITERALS with a reason.
    Either way it must fail here, loudly, instead of slipping past.
    """
    tree = _parse("scoring/root_cause.py")
    extra = _key_like_refs(tree) - _targeted_refs(tree) - _cause_keys(tree)
    assert not extra, (
        f"hyphenated literals in root_cause.py that are neither a "
        f"targeted ref nor a cause key: {sorted(extra)}. If one is a "
        f"dead mapping, remove it; if it is a genuine non-key literal, "
        f"classify it in NON_KEY_LITERALS with a reason.")


def test_non_key_literals_are_current():
    """NON_KEY_LITERALS must name only literals still in the file."""
    tree = _parse("scoring/root_cause.py")
    present = {n.value for n in ast.walk(tree)
               if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    stale = sorted(k for k in NON_KEY_LITERALS if k not in present)
    assert not stale, f"NON_KEY_LITERALS names strings no longer in root_cause.py: {stale}"


def test_every_written_key_is_mapped_or_deliberately_unmapped():
    """A new check key fails here until it gets a mapping decision."""
    tree = _parse("scoring/root_cause.py")
    referenced = (_string_constants(tree) & _written_keys()) | _targeted_refs(tree)
    unmapped = _written_keys() - referenced
    unexpected = {k for k in unmapped
                  if k not in EXPECTED_UNMAPPED
                  and not any(k.startswith(p) for p in DYNAMIC_PREFIXES)}
    assert not unexpected, (
        f"written issue keys with no root-cause mapping and no audit "
        f"verdict: {sorted(unexpected)}. Add a mapping in "
        f"scoring/root_cause.py (see test_root_cause_round42.py for the "
        f"pattern) or classify the key in EXPECTED_UNMAPPED with a reason.")


def test_decision_list_is_current():
    """EXPECTED_UNMAPPED must name only live, still-unmapped keys."""
    tree = _parse("scoring/root_cause.py")
    referenced = (_string_constants(tree) & _written_keys()) | _targeted_refs(tree)
    written = _written_keys()
    assert EXPECTED_UNMAPPED == sorted(EXPECTED_UNMAPPED), "keep EXPECTED_UNMAPPED sorted"
    stale = [k for k in EXPECTED_UNMAPPED if k not in written]
    assert not stale, f"EXPECTED_UNMAPPED names keys no check writes any more: {stale}"
    remapped = [k for k in EXPECTED_UNMAPPED if k in referenced]
    assert not remapped, f"EXPECTED_UNMAPPED names keys that now have a mapping: {remapped}"


def test_dynamic_families_still_come_from_their_source():
    """The version-mismatch-* family is still written by a check."""
    text = (ROOT / "checks/site_quality/__init__.py").read_text()
    assert 'key=f"version-mismatch-' in text, "version-mismatch writer moved or renamed"


def test_digest_highlight_sets_match_their_causes():
    """CONTACT_KEYS / FOOTER_KEYS mirror the cause key sets (B-N44 class)."""
    rc = _parse("scoring/root_cause.py")
    review = _parse("api/ai_review.py")
    assert _named_set(review, "CONTACT_KEYS") == _cause_key_tuple(rc, "contact_integrity"), (
        "CONTACT_KEYS drifted from the contact_integrity cause keys")
    assert _named_set(review, "FOOTER_KEYS") == _cause_key_tuple(rc, "template_chrome"), (
        "FOOTER_KEYS drifted from the template_chrome cause keys")


def test_chat_key_lists_are_written_keys():
    """Chat NAP keys and intent-handler keys must all be live keys."""
    rc = _parse("scoring/root_cause.py")
    chat_tree = _parse("api/chat.py")
    assert _named_set(chat_tree, "NAP_KEYS") == _cause_key_tuple(rc, "nap_consistency"), (
        "chat NAP_KEYS drifted from the nap_consistency cause keys")
    assert _phone_handler_keys(chat_tree) == {"phone-invalid", "phone-area-code-city", "multi-number-routing"}, (
        "_answer_phone must cover all three phone keys")
    unknown = _chat_handler_keys(chat_tree) - _written_keys()
    assert not unknown, f"chat handlers look up keys no check writes: {sorted(unknown)}"
