"""Tests for the local linking engine (new files only). Mocked SQLite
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
from checks.linking.classify import build_simhash_clusters, classify_page, classify_pages  # noqa: E402
from checks.linking.grouping import group_valid_pages  # noqa: E402
from checks.linking.pagination import detect_pagination, generate_server_rules, parse_pagination, resolve_redirect_conflicts  # noqa: E402
from checks.linking.recommend import authority, recommend_links, suggest_anchor  # noqa: E402
from checks.linking.store import LINKING_METADATA, tables_exist, write_results  # noqa: E402
from checks.linking.tfidf import build_tfidf_index, pairwise_similarities  # noqa: E402
from crawler.parse import simhash  # noqa: E402
from db.models import Base, Crawl, GscData, Link, Page, PageHtml, Site  # noqa: E402
import run_linking  # noqa: E402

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
         "word_count": 300, "title": "Page " + url.split("/")[-2] if url.endswith("/") else "Page",
         "meta_description": "Meta for " + url, "h1": [], "headings": {},
         "canonical": None, "meta_robots": "", "content_hash": None,
         "simhash": None, "inlinks": 0, "outlinks": 0, "depth": 1, "final_url": None}
    d.update(kw)
    return d


def _simhash_for(text):
    return simhash(_words(text).split())


def _near_dup_pair(url_a, url_b, base_text):
    a = _words(base_text) + " dallas"
    b = _words(base_text) + " austin"
    return (page_dict(url_a, title="City page", meta_description="City page meta",
                      simhash=simhash(a.split()), content_hash="hash-a"),
            page_dict(url_b, title="City page", meta_description="City page meta",
                      simhash=simhash(b.split()), content_hash="hash-b"))


# ---------- classification ----------

def test_classify_valid_page():
    p = page_dict(BASE + "/about/", title="About Us", meta_description="About our company")
    assert classify_page(p)["classification"] == "valid"


def test_classify_404_and_500_invalid():
    assert classify_page(page_dict(BASE + "/gone/", status=404))["reason_code"] == "status_404"
    assert classify_page(page_dict(BASE + "/boom/", status=500))["classification"] == "invalid"


def test_classify_empty_page_invalid():
    c = classify_page(page_dict(BASE + "/empty/", word_count=0))
    assert c["classification"] == "invalid" and c["reason_code"] == "empty_page"
    assert classify_page(page_dict(BASE + "/none/", word_count=None))["reason_code"] == "empty_page"


def test_classify_redirect_loop_invalid():
    p = page_dict(BASE + "/loop/", status=301, final_url=BASE + "/loop/",
                  index_reason="Redirect loop detected")
    assert classify_page(p)["reason_code"] == "redirect_loop"


def test_classify_canonical_to_broken_invalid():
    target = page_dict(BASE + "/gone/", status=404)
    p = page_dict(BASE + "/page/", canonical=BASE + "/gone/")
    c = classify_page(p, canonical_lookup={BASE + "/gone/": target})
    assert c["classification"] == "invalid" and c["reason_code"] == "canonical_to_broken"


def test_classify_spam_near_duplicate_cluster():
    base = "custom printed boxes for every brand shipped fast with quality material"
    pages = []
    for city in ("dallas", "austin", "houston", "plano", "frisco"):
        pages.append(page_dict(f"{BASE}/boxes-{city}/", title=f"Boxes {city}",
                               meta_description=f"Boxes in {city}",
                               simhash=simhash((_words(base) + f" {city}").split())))
    clusters = build_simhash_clusters(pages)
    assert len(clusters) == 1 and len(clusters[0]) == 5
    out = classify_pages(pages)
    assert all(c["classification"] == "spam" and c["reason_code"] == "near_duplicate_cluster" for c in out)
    assert out[0]["evidence"]["simhash_cluster_size"] == 5


def test_classify_spam_duplicate_title_meta():
    pages = []
    for i in range(5):
        pages.append(page_dict(f"{BASE}/p{i}/", title="Best Printed Boxes",
                               meta_description="We print the best boxes",
                               simhash=_simhash_for(f"unique body text number {i} about packaging design")))
    out = classify_pages(pages)
    assert all(c["reason_code"] == "duplicate_title_meta" for c in out)


def test_classify_spam_thin_doorway():
    base = "custom printed boxes for every brand shipped fast with quality material"
    pages = [page_dict(f"{BASE}/door-{c}/", title=f"Door {c}", meta_description=f"Door {c}",
                       word_count=30, simhash=simhash((_words(base) + f" {c}").split()))
             for c in ("dallas", "austin", "houston")]
    out = classify_pages(pages)
    assert all(c["reason_code"] == "thin_doorway" for c in out)


def test_classify_spam_keyword_stuffed():
    text = ("boxes " * 40) + ("custom printed packaging ships fast with quality material for brands " * 10)
    p = page_dict(BASE + "/stuffed/", title="Printed Boxes", meta_description="Boxes",
                  word_count=140)
    c = classify_page(p, visible_text=text)
    assert c["classification"] == "spam" and c["reason_code"] == "keyword_stuffed"
    assert c["evidence"]["top_term"] == "boxes" and c["evidence"]["top_term_share"] > 0.25


# ---------- pagination ----------

def _blog_pages():
    base = page_dict(BASE + "/blog/", title="Blog", meta_description="Blog",
                     content_hash="base-hash", simhash=_simhash_for("blog listing posts news updates"),
                     word_count=500)
    p2 = page_dict(BASE + "/blog/page/2/", title="Blog", meta_description="Blog",
                   content_hash="base-hash", simhash=_simhash_for("blog listing posts news updates"),
                   word_count=500)
    p3 = page_dict(BASE + "/blog/page/3/", title="Gardening Tips", meta_description="Garden",
                   content_hash="other-hash", simhash=_simhash_for("totally different gardening article soil"),
                   word_count=480)
    return base, p2, p3


def test_pagination_duplicate_301():
    base, p2, p3 = _blog_pages()
    reds = detect_pagination([base, p2, p3])
    assert len(reds) == 1
    assert reds[0]["source_url"] == BASE + "/blog/page/2/" and reds[0]["target_url"] == BASE + "/blog/"
    assert reds[0]["code"] == 301 and "content_hash_exact" in reds[0]["evidence"]["signals"]
    assert all(r["source_url"] != BASE + "/blog/" for r in reds)


def test_pagination_query_param_and_302():
    base = page_dict(BASE + "/shop/", title="Shop", meta_description="Shop",
                     content_hash="shop-hash", word_count=400)
    q3 = page_dict(BASE + "/shop/?page=3", title="Shop", meta_description="Shop",
                   content_hash="shop-hash", word_count=400)
    p2 = page_dict(BASE + "/shop/page/2/", title="Shop", meta_description="Shop",
                   content_hash="shop-hash", word_count=400, status=302)
    reds = {r["source_url"]: r for r in detect_pagination([base, q3, p2])}
    assert reds[BASE + "/shop/?page=3"]["code"] == 301
    assert reds[BASE + "/shop/page/2/"]["code"] == 302
    assert "currently returns 302" in reds[BASE + "/shop/page/2/"]["reason"]


def test_pagination_never_redirects_page1_and_non_duplicates():
    base, _p2, p3 = _blog_pages()
    reds = detect_pagination([base, p3])
    assert reds == []
    assert parse_pagination(BASE + "/blog/page/1/")["number"] == 1


def test_pagination_numeric_suffix_needs_base():
    base = page_dict(BASE + "/blog/", title="Blog", meta_description="Blog",
                     content_hash="b-hash", word_count=500)
    two = page_dict(BASE + "/blog/2/", title="Blog", meta_description="Blog",
                    content_hash="b-hash", word_count=500)
    assert len(detect_pagination([base, two])) == 1
    assert detect_pagination([two]) == []


def test_server_rules_header_and_content():
    rules = generate_server_rules([{"source_url": BASE + "/blog/page/2/", "target_url": BASE + "/blog/",
                                    "code": 301, "reason": "x", "evidence": {}}])
    assert "Generated rules, review before applying, never auto-applied" in rules["apache"]
    assert "Generated rules, review before applying, never auto-applied" in rules["nginx"]
    assert "Redirect 301 /blog/page/2/" in rules["apache"]
    assert "return 301" in rules["nginx"]


# ---------- TF-IDF grouping ----------

def _ceramic_docs():
    return [
        {"url": BASE + "/ceramic-coating/", "title": "Ceramic Coating Services",
         "h1": ["Ceramic Coating"], "headings": ["Protection", "Warranty"],
         "text": "ceramic coating protects car paint from sun scratches road dirt with professional application warranty maintenance"},
        {"url": BASE + "/ceramic-coating-care/", "title": "Ceramic Coating Care Guide",
         "h1": ["Caring for Ceramic Coating"], "headings": ["Washing", "Maintenance"],
         "text": "ceramic coating care washing maintenance protects car paint application tips for coated vehicles"},
        {"url": BASE + "/gardening-tools/", "title": "Gardening Tools for Soil",
         "h1": ["Garden Tools"], "headings": ["Shovels", "Soil"],
         "text": "gardening tools shovels soil compost planting vegetables garden beds watering"},
    ]


def test_tfidf_grouping_clusters_topical_pages():
    docs = _ceramic_docs()
    index = build_tfidf_index(docs)
    sims = pairwise_similarities(index)
    grouped = group_valid_pages(index, sims)
    assert len(grouped["clusters"]) == 1
    cluster = grouped["clusters"][0]
    assert BASE + "/ceramic-coating/" in cluster["urls"]
    assert BASE + "/ceramic-coating-care/" in cluster["urls"]
    assert BASE + "/gardening-tools/" not in cluster["urls"]
    assert BASE + "/gardening-tools/" in grouped["unclustered"]
    assert cluster["top_terms"] and "ceramic" in cluster["top_terms"] or "coating" in cluster["top_terms"]


# ---------- recommendations ----------

def _rec_pages():
    docs = _ceramic_docs()
    pages = []
    for i, d in enumerate(docs):
        pages.append(page_dict(d["url"], title=d["title"], h1=d["h1"],
                               inlinks=[12, 0, 3][i], depth=[1, 2, 1][i],
                               simhash=_simhash_for(d["text"] + f" unique{i}")))
    return docs, pages


def test_recommendation_exclusions_and_cap():
    docs, pages = _rec_pages()
    index = build_tfidf_index(docs)
    sims = pairwise_similarities(index)
    grouping = group_valid_pages(index, sims)
    links = [{"from_url": BASE + "/ceramic-coating/", "to_url": BASE + "/ceramic-coating-care/",
              "anchor": "care", "internal": True, "nofollow": False, "zone": "main"}]
    texts = {d["url"]: d["text"] for d in docs}
    recs, summary = recommend_links(pages, index, sims, links, grouping["cluster_of"], texts)
    pairs = {(r["source_url"], r["target_url"]) for r in recs}
    assert (BASE + "/ceramic-coating/", BASE + "/ceramic-coating-care/") not in pairs  # already linked
    assert not any(a == b for a, b in pairs)  # self excluded
    assert all(r["score"] <= 1.0 for r in recs)
    per_page = {}
    for r in recs:
        per_page[r["source_url"]] = per_page.get(r["source_url"], 0) + 1
    assert all(n <= 5 for n in per_page.values())
    # The orphan care page still gets recommended from the gardening page? No:
    # gardening is unrelated, so the care page has no recommendation source left.
    assert summary["orphan_pages"] == [BASE + "/ceramic-coating-care/"]


def test_recommendation_excludes_nonvalid_and_nearduplicate_targets():
    docs, pages = _rec_pages()
    broken = page_dict(BASE + "/broken/", title="Ceramic Coating Broken", inlinks=5)
    near_a, near_b = _near_dup_pair(BASE + "/dup-a/", BASE + "/dup-b/",
                                    "ceramic coating protects car paint from sun")
    valid = [pages[0], near_a]
    docs2 = [{"url": pages[0]["url"], "title": "Ceramic Coating Services", "h1": ["Ceramic Coating"],
              "headings": [], "text": "ceramic coating protects car paint application warranty"},
             {"url": near_a["url"], "title": "City page", "h1": [], "headings": [],
              "text": "ceramic coating protects car paint from sun dallas"}]
    index = build_tfidf_index(docs2)
    sims = pairwise_similarities(index)
    recs, _ = recommend_links(valid, index, sims, [], {}, {d["url"]: d["text"] for d in docs2})
    assert recs == []  # only candidate is a near-duplicate of the source
    assert broken["url"] not in [r["target_url"] for r in recs]


def test_recommendation_score_formula():
    docs, pages = _rec_pages()
    index = build_tfidf_index(docs)
    sims = pairwise_similarities(index)
    grouping = group_valid_pages(index, sims)
    recs, _ = recommend_links(pages, index, sims, [], grouping["cluster_of"],
                              {d["url"]: d["text"] for d in docs})
    assert recs
    for r in recs:
        c = r["components"]
        expected = round(0.5 * c["similarity"] + 0.2 * c["authority"] + 0.15 * c["orphan_boost"]
                         + 0.15 * c["cluster_coherence"], 3)
        assert r["score"] == expected
        assert r["similarity"] == round(c["similarity"] * 100, 1)
    assert authority(10, 1) == 0.5  # min(10,20)/20 * depth factor 1.0
    assert authority(0, 3) == 0.0


def test_anchor_in_source_text_preferred():
    text = "Our ceramic coating care routine keeps the paint safe for years."
    target = page_dict(BASE + "/care/", title="Ceramic Coating Care", h1=["Ceramic Coating Care"])
    anchor, source = suggest_anchor(text, target)
    assert source == "in-source-text"
    assert "ceramic coating care" in anchor.lower()


def test_anchor_target_title_fallback():
    target = page_dict(BASE + "/care/", title="Ceramic Coating Care", h1=["Ceramic Coating Care"])
    anchor, source = suggest_anchor("Nothing relevant here at all.", target)
    assert source == "target-title" and anchor == "Ceramic Coating Care"


# ---------- end to end + CLI + migration ----------

def _build_crawl(session):
    site = Site(domain="example.com", start_url=BASE + "/")
    session.add(site)
    session.flush()
    crawl = Crawl(site_id=site.id, status="done")
    session.add(crawl)
    session.flush()
    return site, crawl


def _html_doc(title, body):
    html = f"<html><head><title>{title}</title></head><body><main><p>{body}</p></main></body></html>"
    return zlib.compress(html.encode())


def _seed_crawl(session):
    _site, crawl = _build_crawl(session)
    docs = _ceramic_docs()
    for i, d in enumerate(docs):
        session.add(Page(crawl_id=crawl.id, url=d["url"], status=200, indexable=True,
                         title=d["title"], meta_description="Meta " + d["title"],
                         h1=d["h1"], headings={}, word_count=300,
                         inlinks=[12, 0, 3][i], depth=[1, 2, 1][i],
                         simhash=_simhash_for(d["text"] + f" unique{i}")))
        session.add(PageHtml(crawl_id=crawl.id, url=d["url"],
                             html=_html_doc(d["title"], d["text"])))
    session.add(Page(crawl_id=crawl.id, url=BASE + "/gone/", status=404, indexable=False,
                     title="Gone", word_count=0))
    session.add(Page(crawl_id=crawl.id, url=BASE + "/blog/", status=200, indexable=True,
                     title="Blog", meta_description="Blog", word_count=500, content_hash="b-hash"))
    session.add(Page(crawl_id=crawl.id, url=BASE + "/blog/page/2/", status=200, indexable=True,
                     title="Blog", meta_description="Blog", word_count=500, content_hash="b-hash"))
    session.commit()
    return crawl.id


def test_analyze_crawl_end_to_end():
    engine = _sqlite_engine()
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    crawl_id = _seed_crawl(session)
    result = analyze_crawl(session, crawl_id)
    assert set(result) >= {"classifications", "redirects", "server_rules", "clusters",
                           "recommendations", "cannibalization", "summary"}
    by_url = {c["url"]: c for c in result["classifications"]}
    assert by_url[BASE + "/gone/"]["classification"] == "invalid"
    assert by_url[BASE + "/ceramic-coating/"]["classification"] == "valid"
    assert len(result["clusters"]) == 2  # ceramic pair + the two identical blog pages
    ceramic = next(c for c in result["clusters"] if BASE + "/ceramic-coating/" in c["urls"])
    assert BASE + "/ceramic-coating-care/" in ceramic["urls"]
    assert all(BASE + "/gardening-tools/" not in c["urls"] for c in result["clusters"])
    assert any(r["source_url"] == BASE + "/blog/page/2/" and r["code"] == 301 for r in result["redirects"])
    assert result["summary"]["orphan_pages"] == sorted([BASE + "/blog/", BASE + "/blog/page/2/",
                                                          BASE + "/ceramic-coating-care/"])
    assert result["summary"]["text_sources"][BASE + "/ceramic-coating/"] == "stored_html"
    assert all(len([r for r in result["recommendations"] if r["source_url"] == u]) <= 5
               for u in {r["source_url"] for r in result["recommendations"]})
    session.close()


def test_cli_writes_csv_html_and_db(tmp_path):
    db_path = tmp_path / "test.db"
    engine = _sqlite_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    LINKING_METADATA.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    crawl_id = _seed_crawl(session)
    session.close()
    assert tables_exist(engine) is True
    outdir = tmp_path / "out"
    outcome = run_linking.run(crawl_id, outdir, factory, engine=engine)
    assert outcome["db_written"] is True
    assert outcome["db_counts"]["url_classifications"] == 6
    assert (outdir / "classifications.csv").exists()
    assert (outdir / "recommendations.csv").exists()
    assert (outdir / "redirects.csv").exists()
    assert (outdir / "cannibalization.csv").exists()
    assert (outdir / "clusters.csv").exists()
    html_text = (outdir / "linking-report.html").read_text()
    assert "Linking report" in html_text and "ceramic-coating" in html_text
    assert "Generated rules, review before applying" in html_text
    check = factory()
    rows = check.execute(__import__("sqlalchemy").text("SELECT COUNT(*) FROM url_classifications")).scalar()
    assert rows == 6
    check.close()


def test_cli_works_without_migration(tmp_path):
    db_path = tmp_path / "test.db"
    engine = _sqlite_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)  # linking tables NOT created
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    crawl_id = _seed_crawl(session)
    session.close()
    assert tables_exist(engine) is False
    outcome = run_linking.run(crawl_id, tmp_path / "out", factory, engine=engine)
    assert outcome["db_written"] is False
    assert (tmp_path / "out" / "linking-report.html").exists()
    assert (tmp_path / "out" / "classifications.csv").exists()


def test_migration_chains_from_current_head():
    import re
    versions = Path(__file__).resolve().parent.parent / "db" / "migrations" / "versions"
    new = versions / "b7c4e2a91f05_linking_tables.py"
    assert new.exists()
    text = new.read_text()
    assert "revision: str = 'b7c4e2a91f05'" in text
    # Previous head = the revision no other migration (except this new one)
    # lists as its down_revision. Works in any tree: standalone (deaac81a81d0)
    # or the rounds tree (553561ac008f).
    revisions, downs = {}, {}
    for f in versions.glob("*.py"):
        src = f.read_text()
        rev = re.search(r"^revision: str = '([0-9a-f]+)'", src, re.M)
        down = re.search(r"^down_revision[^=]*= '([0-9a-f]+)'", src, re.M)
        if rev:
            revisions[f.name] = rev.group(1)
        if down:
            downs[f.name] = down.group(1)
    # Later migrations build on this one; leave them (and their links) out.
    later, grew = {"b7c4e2a91f05"}, True
    while grew:
        grew = False
        for k, d in downs.items():
            if d in later and revisions.get(k) not in later:
                later.add(revisions[k])
                grew = True
    others_down = {v for k, v in downs.items() if revisions.get(k) not in later}
    prev_heads = {r for r in revisions.values() if r not in later and r not in others_down}
    assert len(prev_heads) == 1, f"expected one previous head, got {prev_heads}"
    prev_head = prev_heads.pop()
    assert f"down_revision: Union[str, None] = '{prev_head}'" in text
    assert "b7c4e2a91f05" not in others_down, "new migration must be the head"
    assert "url_classifications" in text and "cannibalization_groups" in text


def test_winner_never_redirected_guard():
    groups = [{"winner_url": BASE + "/winner/", "losers": [{"url": BASE + "/loser/"}]}]
    redirects = [{"source_url": BASE + "/winner/", "target_url": BASE + "/loser/", "code": 301,
                  "reason": "bad", "evidence": {}},
                 {"source_url": BASE + "/loser/", "target_url": BASE + "/winner/", "code": 301,
                  "reason": "good", "evidence": {}}]
    kept, dropped = resolve_redirect_conflicts(redirects, groups)
    assert len(kept) == 1 and kept[0]["source_url"] == BASE + "/loser/"
    assert len(dropped) == 1 and dropped[0]["source_url"] == BASE + "/winner/"


# ---------- regression tests (review 2026-12-04) ----------

def test_no_duplicate_redirects_when_pagination_meets_cannibalization():
    """A duplicate paginated page that is also a cannibalization loser
    must appear once in the redirect map, not once per detector."""
    engine = _sqlite_engine()
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    _site, crawl = _build_crawl(session)
    for url, inlinks in ((BASE + "/blog/", 8), (BASE + "/blog/page/2/", 0)):
        session.add(Page(crawl_id=crawl.id, url=url, status=200, indexable=True,
                         title="Blog", meta_description="Blog", h1=["Blog"],
                         word_count=500, content_hash="b-hash", inlinks=inlinks, depth=1))
        session.add(PageHtml(crawl_id=crawl.id, url=url,
                             html=_html_doc("Blog", "blog listing posts news updates " * 20)))
    session.commit()
    result = analyze_crawl(session, crawl.id)
    assert len(result["cannibalization"]["groups"]) == 1
    assert result["cannibalization"]["groups"][0]["losers"][0]["redirect_to_winner"] is True
    keys = [(r["source_url"], r["target_url"], r["code"]) for r in result["redirects"]]
    assert len(keys) == len(set(keys)), f"duplicate redirects: {keys}"
    assert keys.count((BASE + "/blog/page/2/", BASE + "/blog/", 301)) == 1
    assert len(result["redirects"]) == 1
    assert result["summary"]["redirects_total"] == 1
    session.close()


def test_classify_tiny_fragment_is_not_keyword_stuffed():
    """A corrupt/near-empty stored-HTML fragment (3 words, one term
    33%) must not be keyword stuffing when the page claims 300 words."""
    p = page_dict(BASE + "/corrupt/", title="Corrupt Page", word_count=300)
    c = classify_page(p, visible_text="garbage not zlib")
    assert c["classification"] == "valid", c
    assert c["reason_code"] == "ok"


def test_csv_sanitizes_formula_cells_but_keeps_numbers():
    """A recommendation anchor starting with '=' (from a crawled
    title) must not open as a formula in Excel; numeric scores stay
    numeric."""
    from checks.linking.report import write_csvs  # noqa: E402
    result = {
        "classifications": [],
        "recommendations": [{
            "source_url": BASE + "/a/", "target_url": BASE + "/b/", "score": 0.5,
            "similarity": 90.0, "shared_terms": ["ceramic"], "suggested_anchor": "=2+5+cmd",
            "anchor_source": "target-title", "reason": "topical", "target_inlinks": 1,
            "components": {"similarity": 0.9, "authority": 0.0, "orphan_boost": 0.5,
                           "cluster_coherence": 0.0}}],
        "redirects": [], "clusters": [],
        "cannibalization": {"groups": [], "gsc_groups": [], "crawl_groups": [],
                            "different_intent_pairs": [], "excluded_pairs": []},
        "summary": {},
    }
    import csv
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        files = write_csvs(result, tmp)
        raw = files["recommendations"].read_text(encoding="utf-8")
        rows = list(csv.DictReader(raw.splitlines()))
        assert rows[0]["suggested_anchor"] == "'=2+5+cmd", raw
        assert rows[0]["score"] == "0.5", raw


def test_anchor_root_url_fallback_is_not_the_hostname():
    """A target with no title/H1 at the site root must not get the
    anchor 'Example.Com' (the hostname is not a path segment)."""
    target = page_dict(BASE + "/", title="", h1=[])
    anchor, source = suggest_anchor("", target)
    assert source == "target-title"
    assert anchor == BASE + "/", anchor


def test_no_redirect_chain_when_cannibalization_winner_is_paginated():
    """Two paginated siblings with no base page: they form a
    cannibalization group, but the loser must NOT 301 to the winner,
    because the winner is itself a paginated page (that would be a
    redirect chain, which the tool's own checks flag)."""
    engine = _sqlite_engine()
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    _site, crawl = _build_crawl(session)
    for url in (BASE + "/blog/page/2/", BASE + "/blog/page/3/"):
        session.add(Page(crawl_id=crawl.id, url=url, status=200, indexable=True,
                         title="Blog", meta_description="Blog", h1=["Blog"],
                         word_count=500, content_hash="b-hash", inlinks=0, depth=2))
        session.add(PageHtml(crawl_id=crawl.id, url=url,
                             html=_html_doc("Blog", "blog listing posts news updates " * 20)))
    session.commit()
    result = analyze_crawl(session, crawl.id)
    assert len(result["cannibalization"]["groups"]) == 1
    loser = result["cannibalization"]["groups"][0]["losers"][0]
    assert loser["redirect_to_winner"] is False
    assert loser["redirect_code"] is None
    assert result["redirects"] == []
    assert result["summary"]["redirects_total"] == 0
    session.close()
