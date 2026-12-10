"""Tests for the cannibalization layer (new file only). Mocked SQLite
in-memory crawls, no live crawl, no network, no AI key. Run: pytest -q
"""
import hashlib
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, event  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from checks.linking import analyze_crawl  # noqa: E402
from checks.linking.cannibalization import (  # noqa: E402
    classify_intent, detect_cannibalization, detect_crawl_cannibalization,
    detect_gsc_cannibalization, jaccard, pair_intent, pick_winner_crawl,
    pick_winner_gsc, same_target_keyword, title_slug_words)
from checks.linking.classify import classify_pages  # noqa: E402
from checks.linking.pagination import resolve_redirect_conflicts  # noqa: E402
from crawler.parse import simhash  # noqa: E402
from db.models import Base, Crawl, GscData, Link, Page, PageHtml, Site  # noqa: E402

BASE = "https://example.com"


def _sqlite_engine(url="sqlite:///:memory:"):
    """SQLite engine with Postgres md5() registered. The live tree defines
    md5() expression indexes on links/pages (Postgres has md5 natively), so
    Base.metadata.create_all fails on plain SQLite without this. Test only."""
    engine = create_engine(url)

    @event.listens_for(engine, "connect")
    def _register_md5(dbapi_connection, connection_record):
        dbapi_connection.create_function(
            "md5", 1, lambda v: hashlib.md5(v.encode()).hexdigest() if v is not None else None,
            deterministic=True)

    return engine


def _words(text, repeat=30):
    return (text + " ") * repeat


def page_dict(url, **kw):
    d = {"url": url, "status": 200, "indexable": True, "index_reason": None,
         "word_count": 300, "title": "Page", "meta_description": "Meta",
         "h1": [], "headings": {}, "canonical": None, "meta_robots": "",
         "content_hash": None, "simhash": None, "inlinks": 0, "outlinks": 0,
         "depth": 1, "final_url": None}
    d.update(kw)
    return d


def _simhash_for(text):
    return simhash(_words(text).split())


# ---------- GSC-confirmed ----------

def test_gsc_confirmed_group_detection():
    rows = [
        {"query": "ceramic coating prices", "page": BASE + "/ceramic-coating/",
         "impressions": 100, "clicks": 10, "position": 8.0},
        {"query": "ceramic coating prices", "page": BASE + "/ceramic-coating-cost/",
         "impressions": 60, "clicks": 5, "position": 12.0},
        {"query": "ceramic coating prices", "page": BASE + "/blog/coating-prices/",
         "impressions": 5, "clicks": 0, "position": 25.0},
    ]
    groups = detect_gsc_cannibalization(rows)
    assert len(groups) == 1
    g = groups[0]
    assert g["confidence"] == "Confirmed" and g["source"] == "gsc"
    assert g["query"] == "ceramic coating prices"
    assert g["winner_url"] == BASE + "/ceramic-coating/"  # best position
    assert g["urls"] == [BASE + "/ceramic-coating/", BASE + "/ceramic-coating-cost/"]
    assert "best position" in g["winner_reason"]


def test_gsc_thresholds_follow_code():
    # Total under 50: no group even with 2 pages.
    rows = [{"query": "q", "page": BASE + "/a/", "impressions": 20, "clicks": 1, "position": 5.0},
            {"query": "q", "page": BASE + "/b/", "impressions": 20, "clicks": 1, "position": 6.0}]
    assert detect_gsc_cannibalization(rows) == []
    # Second page under 20% share (and under the 10-impression floor): no group.
    rows = [{"query": "q", "page": BASE + "/a/", "impressions": 45, "clicks": 1, "position": 5.0},
            {"query": "q", "page": BASE + "/b/", "impressions": 5, "clicks": 0, "position": 6.0}]
    assert detect_gsc_cannibalization(rows) == []
    # Position worse than 30: no group.
    rows = [{"query": "q", "page": BASE + "/a/", "impressions": 40, "clicks": 1, "position": 5.0},
            {"query": "q", "page": BASE + "/b/", "impressions": 30, "clicks": 1, "position": 35.0}]
    assert detect_gsc_cannibalization(rows) == []


def test_gsc_winner_best_position_then_clicks():
    rows = [{"query": "q", "page": BASE + "/a/", "impressions": 50, "clicks": 9, "position": 7.0},
            {"query": "q", "page": BASE + "/b/", "impressions": 50, "clicks": 2, "position": 7.0}]
    assert pick_winner_gsc(rows)["page"] == BASE + "/a/"  # same position, more clicks
    rows[0]["position"], rows[1]["position"] = 9.0, 7.0
    assert pick_winner_gsc(rows)["page"] == BASE + "/b/"  # better position wins over clicks


# ---------- crawl-only ----------

def _ceramic_pair():
    a = page_dict(BASE + "/ceramic-coating/", title="Ceramic Coating Services",
                  h1=["Ceramic Coating Services"], inlinks=12, depth=1, word_count=800,
                  simhash=_simhash_for("ceramic coating service packages protect car paint professional application warranty"))
    b = page_dict(BASE + "/ceramic-coating-services/", title="Ceramic Coating Services",
                  h1=["Ceramic Coating Services"], inlinks=2, depth=2, word_count=400,
                  simhash=_simhash_for("ceramic coating service cost price packages for cars trucks detailing"))
    return a, b


def test_crawl_only_jaccard_group():
    a, b = _ceramic_pair()
    assert jaccard(title_slug_words(a), title_slug_words(b)) >= 0.6
    assert same_target_keyword(a, b) == "ceramic coating services"
    out = detect_crawl_cannibalization([a, b], [])
    assert len(out["groups"]) == 1
    g = out["groups"][0]
    assert g["confidence"] == "Likely" and g["source"] == "crawl-only"
    assert g["winner_url"] == BASE + "/ceramic-coating/"
    assert g["losers"][0]["url"] == BASE + "/ceramic-coating-services/"
    assert g["losers"][0]["redirect_to_winner"] is False  # not a near-duplicate
    assert out["different_intent_pairs"] == []


def test_tag_archive_vs_page_is_cannibalization():
    tag = page_dict(BASE + "/tag/ceramic-coating/", title="Ceramic Coating",
                    h1=["Ceramic Coating"], inlinks=3, depth=2, word_count=200,
                    simhash=_simhash_for("ceramic coating tag archive listing posts articles"))
    real = page_dict(BASE + "/ceramic-coating/", title="Ceramic Coating",
                     h1=["Ceramic Coating"], inlinks=9, depth=1, word_count=700,
                     simhash=_simhash_for("ceramic coating service protects car paint application warranty"))
    assert classify_intent(tag) == "archive"
    assert pair_intent(tag, real) == "same"
    out = detect_crawl_cannibalization([tag, real], [])
    assert len(out["groups"]) == 1
    assert out["groups"][0]["winner_url"] == BASE + "/ceramic-coating/"


def test_winner_selection_crawl():
    pages = [
        page_dict(BASE + "/a/", inlinks=12, depth=2, word_count=900),
        page_dict(BASE + "/b/", inlinks=12, depth=1, word_count=400),
        page_dict(BASE + "/c/", inlinks=20, depth=3, word_count=100),
    ]
    assert pick_winner_crawl(pages)["url"] == BASE + "/c/"  # most inlinks wins
    assert pick_winner_crawl(pages[:2])["url"] == BASE + "/b/"  # tie inlinks, shallower wins
    tied = [page_dict(BASE + "/a/", inlinks=5, depth=1, word_count=400),
            page_dict(BASE + "/b/", inlinks=5, depth=1, word_count=900)]
    assert pick_winner_crawl(tied)["url"] == BASE + "/b/"  # tie inlinks+depth, more words wins


def test_different_intent_pair_still_gets_link():
    service = page_dict(BASE + "/ceramic-coating/", title="Ceramic Coating Services",
                        h1=["Ceramic Coating Services"], inlinks=12, depth=1, word_count=800,
                        simhash=_simhash_for("ceramic coating service packages protect car paint professional application warranty price"))
    blog = page_dict(BASE + "/blog/ceramic-coating-guide/", title="Ceramic Coating Guide: How to Protect Your Car",
                     h1=["Ceramic Coating Guide"], inlinks=0, depth=2, word_count=900,
                     simhash=_simhash_for("ceramic coating guide explains how coating protects car paint application steps maintenance tips washing"))
    assert classify_intent(service) == "service" and classify_intent(blog) == "blog"
    assert pair_intent(service, blog) == "different"
    from checks.linking.tfidf import build_tfidf_index, pairwise_similarities
    docs = [{"url": service["url"], "title": service["title"], "h1": service["h1"], "headings": [],
             "text": "ceramic coating service packages protect car paint professional application warranty price"},
            {"url": blog["url"], "title": blog["title"], "h1": blog["h1"], "headings": [],
             "text": "ceramic coating guide explains how coating protects car paint application steps maintenance tips washing"}]
    sims = pairwise_similarities(build_tfidf_index(docs))
    assert sims and sims[0][2] >= 0.5
    out = detect_crawl_cannibalization([service, blog], sims)
    assert out["groups"] == []
    assert len(out["different_intent_pairs"]) == 1
    assert out["different_intent_pairs"][0]["shared_keyword"] == "ceramic coating"


def _seed(session, pages, links=None, gsc_rows=None, html_texts=None):
    site = Site(domain="example.com", start_url=BASE + "/")
    session.add(site)
    session.flush()
    crawl = Crawl(site_id=site.id, status="done")
    session.add(crawl)
    session.flush()
    for p in pages:
        session.add(Page(crawl_id=crawl.id, url=p["url"], status=p["status"],
                         indexable=p["indexable"], title=p["title"],
                         meta_description=p["meta_description"], h1=p["h1"],
                         headings={}, word_count=p["word_count"], inlinks=p["inlinks"],
                         depth=p["depth"], simhash=p["simhash"],
                         content_hash=p["content_hash"]))
        text = (html_texts or {}).get(p["url"])
        if text:
            html = f"<html><head><title>{p['title']}</title></head><body><main><p>{text}</p></main></body></html>"
            session.add(PageHtml(crawl_id=crawl.id, url=p["url"], html=zlib.compress(html.encode())))
    for l in links or []:
        session.add(Link(crawl_id=crawl.id, from_url=l[0], to_url=l[1], anchor="x",
                         internal=True, nofollow=False, zone="main"))
    if gsc_rows:
        session.add(GscData(crawl_id=crawl.id, kind="summary", data={"rows": gsc_rows}))
    session.commit()
    return crawl.id


def _engine_session():
    engine = _sqlite_engine()
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_same_intent_pair_gets_cannibalization_and_no_mutual_link():
    a, b = _ceramic_pair()
    texts = {a["url"]: "ceramic coating service packages protect car paint professional application warranty",
             b["url"]: "ceramic coating service cost price packages for cars trucks detailing"}
    session = _engine_session()
    crawl_id = _seed(session, [a, b], html_texts=texts)
    result = analyze_crawl(session, crawl_id)
    can = result["cannibalization"]
    assert len(can["groups"]) == 1
    assert can["groups"][0]["winner_url"] == a["url"]
    pairs = {(r["source_url"], r["target_url"]) for r in result["recommendations"]}
    assert (a["url"], b["url"]) not in pairs
    assert (b["url"], a["url"]) not in pairs
    session.close()


def test_different_intent_pair_end_to_end_gets_link():
    service = page_dict(BASE + "/ceramic-coating/", title="Ceramic Coating Services",
                        h1=["Ceramic Coating Services"], inlinks=12, depth=1, word_count=800,
                        simhash=_simhash_for("ceramic coating service packages protect car paint professional application warranty price"))
    blog = page_dict(BASE + "/blog/ceramic-coating-guide/", title="Ceramic Coating Guide: How to Protect Your Car",
                     h1=["Ceramic Coating Guide"], inlinks=0, depth=2, word_count=900,
                     simhash=_simhash_for("ceramic coating guide explains how coating protects car paint application steps maintenance tips washing"))
    texts = {service["url"]: "ceramic coating service packages protect car paint professional application warranty price",
             blog["url"]: "ceramic coating guide explains how coating protects car paint application steps maintenance tips washing"}
    session = _engine_session()
    crawl_id = _seed(session, [service, blog], html_texts=texts)
    result = analyze_crawl(session, crawl_id)
    assert result["cannibalization"]["groups"] == []
    assert len(result["cannibalization"]["different_intent_pairs"]) == 1
    pairs = {(r["source_url"], r["target_url"]) for r in result["recommendations"]}
    assert (service["url"], blog["url"]) in pairs or (blog["url"], service["url"]) in pairs
    session.close()


def test_loser_301_only_on_near_duplicate():
    base_text = "ceramic coating protects car paint from sun scratches and road dirt"
    winner = page_dict(BASE + "/ceramic-coating/", title="Ceramic Coating Services",
                       h1=["Ceramic Coating Services"], inlinks=12, depth=1, word_count=800,
                       content_hash="hash-w",
                       simhash=simhash((_words(base_text) + " dallas").split()))
    near_loser = page_dict(BASE + "/ceramic-coating-dallas/", title="Ceramic Coating Services",
                           h1=["Ceramic Coating Services"], inlinks=2, depth=2, word_count=780,
                           content_hash="hash-n",
                           simhash=simhash((_words(base_text) + " austin").split()))
    far_winner = page_dict(BASE + "/paint-protection-film/", title="Paint Protection Film Services",
                           h1=["Paint Protection Film Services"], inlinks=10, depth=1, word_count=700,
                           content_hash="hash-f",
                           simhash=_simhash_for("paint protection film clear bra covers car paint stone chips"))
    far_loser = page_dict(BASE + "/paint-protection-film-services/", title="Paint Protection Film Services",
                          h1=["Paint Protection Film Services"], inlinks=1, depth=2, word_count=300,
                          content_hash="hash-fl",
                          simhash=_simhash_for("paint protection film prices packages installation warranty shop"))
    texts = {p["url"]: "ceramic coating paint protection" for p in (winner, near_loser, far_winner, far_loser)}
    session = _engine_session()
    crawl_id = _seed(session, [winner, near_loser, far_winner, far_loser], html_texts=texts)
    result = analyze_crawl(session, crawl_id)
    redirects = {(r["source_url"], r["target_url"]): r for r in result["redirects"]}
    assert (near_loser["url"], winner["url"]) in redirects
    assert redirects[(near_loser["url"], winner["url"])]["code"] == 301
    assert (far_loser["url"], far_winner["url"]) not in redirects
    # And no winner is ever a redirect source to its loser.
    for g in result["cannibalization"]["groups"]:
        loser_urls = {l["url"] for l in g["losers"]}
        assert not any(r["source_url"] == g["winner_url"] and r["target_url"] in loser_urls
                       for r in result["redirects"])
    session.close()


def test_gsc_group_end_to_end_and_excluded_pairs():
    a = page_dict(BASE + "/ceramic-coating/", title="Ceramic Coating Services",
                  h1=["Ceramic Coating"], inlinks=12, depth=1, word_count=800,
                  simhash=_simhash_for("ceramic coating service protects car paint application warranty"))
    b = page_dict(BASE + "/ceramic-coating-cost/", title="Ceramic Coating Cost Guide",
                  h1=["Ceramic Coating Cost"], inlinks=4, depth=2, word_count=600,
                  simhash=_simhash_for("ceramic coating cost price packages cars trucks detailing shop"))
    rows = [
        {"query": "ceramic coating prices", "page": a["url"], "impressions": 100, "clicks": 10, "position": 8.0},
        {"query": "ceramic coating prices", "page": b["url"], "impressions": 60, "clicks": 5, "position": 12.0},
    ]
    texts = {a["url"]: "ceramic coating service protects car paint application warranty",
             b["url"]: "ceramic coating cost price packages cars trucks detailing shop"}
    session = _engine_session()
    crawl_id = _seed(session, [a, b], gsc_rows=rows, html_texts=texts)
    result = analyze_crawl(session, crawl_id)
    can = result["cannibalization"]
    assert len(can["gsc_groups"]) == 1 and can["gsc_groups"][0]["confidence"] == "Confirmed"
    assert can["gsc_groups"][0]["winner_url"] == a["url"]
    assert [a["url"], b["url"]] in can["excluded_pairs"] or [b["url"], a["url"]] in can["excluded_pairs"]
    pairs = {(r["source_url"], r["target_url"]) for r in result["recommendations"]}
    assert (a["url"], b["url"]) not in pairs and (b["url"], a["url"]) not in pairs
    session.close()


def test_detect_cannibalization_gsc_wins_over_crawl():
    a, b = _ceramic_pair()
    rows = [{"query": "ceramic coating", "page": a["url"], "impressions": 100, "clicks": 10, "position": 8.0},
            {"query": "ceramic coating", "page": b["url"], "impressions": 60, "clicks": 5, "position": 12.0}]
    out = detect_cannibalization([a, b], [], gsc_rows=rows)
    assert len(out["gsc_groups"]) == 1 and out["crawl_groups"] == []
    assert len(out["groups"]) == 1 and out["groups"][0]["confidence"] == "Confirmed"


# ---------- regression tests (review 2026-12-04) ----------

def test_gsc_winner_not_in_crawl_does_not_crash():
    """A GSC group whose winning page was never crawled (GSC often
    reports URLs the crawler did not store) must not crash the
    analysis: the group is still reported, and no loser gets a
    redirect to a winner the tool has never seen."""
    rows = [
        {"query": "ghost query", "page": BASE + "/not-in-crawl/",
         "impressions": 200, "clicks": 20, "position": 5.0},
        {"query": "ghost query", "page": BASE + "/ceramic-coating/",
         "impressions": 100, "clicks": 8, "position": 9.0},
    ]
    known = page_dict(BASE + "/ceramic-coating/", title="Ceramic Coating Services",
                      h1=["Ceramic Coating Services"], inlinks=12, depth=1, word_count=800,
                      simhash=_simhash_for("ceramic coating service protects car paint"))
    groups = detect_gsc_cannibalization(rows, {known["url"]: known})
    assert len(groups) == 1
    assert groups[0]["winner_url"] == BASE + "/not-in-crawl/"
    assert groups[0]["confidence"] == "Confirmed"
    assert all(l["redirect_to_winner"] is False for l in groups[0]["losers"])
    assert [l["url"] for l in groups[0]["losers"]] == [BASE + "/ceramic-coating/"]
    # End to end: the same rows inside detect_cannibalization.
    out = detect_cannibalization([known], [], rows, {known["url"]: known})
    assert len(out["gsc_groups"]) == 1
    assert out["gsc_groups"][0]["winner_url"] == BASE + "/not-in-crawl/"


def test_gsc_rows_with_missing_keys_do_not_crash():
    """GSC rows missing clicks fall back to 0 instead of KeyError.
    (A row missing position or impressions is still filtered out of
    the competing set by the thresholds, which is correct.)"""
    rows = [
        {"query": "partial data", "page": BASE + "/a/",
         "impressions": 100, "position": 8.0},
        {"query": "partial data", "page": BASE + "/b/",
         "impressions": 60, "clicks": 5, "position": 12.0},
    ]
    groups = detect_gsc_cannibalization(rows, {})
    assert len(groups) == 1
    assert groups[0]["winner_url"] in (BASE + "/a/", BASE + "/b/")
    assert groups[0]["pages"][0]["clicks"] in (0, 5)


def test_crawl_groups_are_capped_so_linking_survives():
    """Twelve near-identical pages on one topic must not collapse
    into a single 12-page cannibalization group: union-find chaining
    would exclude every pair inside it from linking and the feature
    would recommend nothing. Groups cap at MAX_CRAWL_GROUP_SIZE."""
    from checks.linking.cannibalization import MAX_CRAWL_GROUP_SIZE  # noqa: E402
    pages = []
    for i in range(12):
        pages.append(page_dict(
            BASE + f"/ceramic-coating/page-{i}/", title="Ceramic Coating Page",
            h1=["Ceramic Coating"], inlinks=1, depth=2, word_count=300,
            simhash=_simhash_for("ceramic coating service protects car paint application warranty")))
    out = detect_crawl_cannibalization(pages, [])
    assert out["groups"], "expected at least one group"
    assert all(len(g["urls"]) <= MAX_CRAWL_GROUP_SIZE for g in out["groups"])
    assert len(out["groups"]) >= 2, "one mega-group means the cap did not split it"
    # And linking still works: pages in different groups may link.
    from checks.linking import analyze_crawl  # noqa: E402
    from sqlalchemy.orm import sessionmaker  # noqa: E402
    engine = _sqlite_engine()
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    site = Site(domain="example.com", start_url=BASE + "/")
    session.add(site)
    session.flush()
    crawl = Crawl(site_id=site.id, status="done")
    session.add(crawl)
    session.flush()
    for i, p in enumerate(pages):
        # Distinct simhash per page (60 unique tokens each): the pages
        # must be similar enough to group via title/TF-IDF, but NOT
        # simhash near-duplicates, or the ranker excludes them as
        # near-duplicates (and classify would spam-flag the cluster)
        # and the recommendation assertion is vacuous.
        # Distinct meta per page too: identical title AND meta on 12
        # pages is (correctly) duplicate_title_meta spam.
        varied = _simhash_for(" ".join(f"p{i}w{k}" for k in range(60)))
        session.add(Page(crawl_id=crawl.id, url=p["url"], status=200, indexable=True,
                         title=p["title"], meta_description=f"Meta {i}", h1=p["h1"],
                         word_count=300, inlinks=1, depth=2, simhash=varied))
        doc = ("<html><body><p>" +
               "ceramic coating service protects car paint application warranty " * 15 +
               "</p></body></html>")
        session.add(PageHtml(crawl_id=crawl.id, url=p["url"],
                             html=zlib.compress(doc.encode())))
    session.commit()
    result = analyze_crawl(session, crawl.id)
    assert result["summary"]["total_recommendations"] > 0, (
        "capped groups must leave linkable pairs: "
        f"{result['summary']['total_recommendations']} recommendations, "
        f"{len(result['cannibalization']['excluded_pairs'])} excluded pairs")
    session.close()
