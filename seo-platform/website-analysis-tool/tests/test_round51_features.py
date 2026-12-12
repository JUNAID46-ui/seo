"""Tests for the dashboard features added together: settings, users and
roles, the weekly checklist, compare and history, alerts, schedules, AI
fixes with WordPress push, AI visibility and AI tool calling in the chat.

Everything runs on in-memory SQLite. The AI model, WordPress, SMTP and
WhatsApp are all faked, so no key and no network are needed.
"""
import json
import sys
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import ai_fixes, alerts, appsettings, automation, chat, chat_tools, insights, users, visibility  # noqa: E402
from db.models import (AiFix, AlertLog, AppSetting, Base, Crawl, Issue, Link, Page, PageHtml, Site,  # noqa: E402
                       TaskStatus, User)
from integrations.wordpress import WordPress  # noqa: E402

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

HTML = b"""<html><head><title>Boiler repair</title></head><body><h1>Boiler repair in Leeds</h1>
<p>We repair boilers and fix leaks across Leeds. Our engineers are Gas Safe registered and arrive within two hours.</p>
<p>Every job comes with a written quote before work starts.</p></body></html>"""


@pytest.fixture
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(eng, "connect")
    def _now(dbapi_conn, rec):
        dbapi_conn.create_function("now", 0, lambda: "2026-12-10 00:00:00")

    Base.metadata.create_all(eng)
    return eng


@pytest.fixture
def s(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)()


@pytest.fixture(autouse=True)
def clean_settings():
    appsettings.set_cache({})
    yield
    appsettings.set_cache({})


def _site(s, domain="example.co.uk", name="Example Plumbing"):
    site = Site(domain=domain, start_url=f"https://{domain}/", client_name=name)
    s.add(site)
    s.flush()
    return site


def _crawl(s, site, health=80, issues=(), errors=(), pages=()):
    c = Crawl(site_id=site.id, status="done", stats={"health": health})
    s.add(c)
    s.flush()
    base = f"https://{site.domain}"
    s.add(Page(crawl_id=c.id, url=f"{base}/", status=200, content_type="text/html", indexable=True, title="Home",
               response_ms=200, word_count=300, depth=0, inlinks=5, source="crawl"))
    for u in errors:
        s.add(Page(crawl_id=c.id, url=f"{base}{u}", status=404, content_type="text/html", indexable=False,
                   source="crawl", depth=1, inlinks=1))
    for p in pages:
        s.add(Page(crawl_id=c.id, source="crawl", content_type="text/html", **p))
    for n, (key, title, cat, pri, pg) in enumerate(issues):
        s.add(Issue(crawl_id=c.id, key=key, module="Test", title=title, detail="d", fix="f", severity="high",
                    impact=3, effort=1, confidence="Confirmed", source="check", pages=list(pg),
                    priority=pri, category=cat))
    s.commit()
    return c


# ---------------------------------------------------------------- settings

def test_settings_db_value_wins_over_env_and_secrets_are_masked(s, monkeypatch):
    monkeypatch.setattr(appsettings.settings, "ai_api_key", "env-key-123456")
    assert appsettings.effective("ai_api_key") == "env-key-123456"
    appsettings.save(s, {"ai_api_key": "db-key-abcdefgh", "agency_name": "Acme SEO", "brand_color": "#112233"})
    appsettings.set_cache({r.key: r.value for r in s.scalars(select(AppSetting))})
    assert appsettings.effective("ai_api_key") == "db-key-abcdefgh"
    view = appsettings.public_view()
    flat = json.dumps(view)
    assert "db-key-abcdefgh" not in flat
    assert "Acme SEO" in flat


def test_settings_empty_secret_keeps_saved_value_and_validates(s):
    appsettings.save(s, {"smtp_password": "secret-one"})
    appsettings.save(s, {"smtp_password": "", "agency_name": "B"})
    assert s.get(AppSetting, "smtp_password").value == "secret-one"
    with pytest.raises(Exception):
        appsettings.save(s, {"brand_color": "red"})
    with pytest.raises(Exception):
        appsettings.save(s, {"report_language": "fr"})


# ---------------------------------------------------------------- users and roles

def test_password_hash_and_session_round_trip():
    h = users.hash_password("correct horse")
    assert users.verify_password("correct horse", h)
    assert not users.verify_password("wrong", h)
    u = User(id=7, email="a@b.co", name="A", password_hash=h, role="admin", token_version=3)
    tok = users.make_session(u)
    assert users.read_session(tok)["uid"] == 7
    assert users.read_session(tok[:-2] + "xx") is None
    assert users.read_session(users.make_session(u, hours=-1)) is None


@pytest.fixture
def mu_client(engine, s, monkeypatch):
    """App with the user middleware, multi-user switched on."""
    monkeypatch.setenv("WAT_MULTI_USER", "on")
    monkeypatch.setattr(users, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    site1, site2 = _site(s, "one.co.uk"), _site(s, "two.co.uk")
    c1, c2 = _crawl(s, site1), _crawl(s, site2)
    app = FastAPI()
    app.include_router(users.router)
    app.add_middleware(users.UserAccessMiddleware)
    app.dependency_overrides[users.db] = lambda: s

    @app.get("/api/sites")
    def sites(request: users.Request):
        ids = users.visible_site_ids(request)
        return [x.id for x in s.scalars(select(Site)) if ids is None or x.id in ids]

    @app.get("/api/crawls/{cid}")
    def crawl(cid: int):
        return {"id": cid}

    @app.delete("/api/crawls/{cid}")
    def delete(cid: int):
        return {"deleted": cid}

    @app.get("/api/settings")
    def get_settings():
        return {}

    @app.put("/api/settings")
    def put_settings():
        return {}

    return TestClient(app), (site1, site2, c1, c2)


def test_first_admin_setup_then_login_required(mu_client):
    client, (site1, site2, c1, c2) = mu_client
    assert client.get("/api/auth/state").json()["needs_setup"] is True
    r = client.post("/api/auth/setup", json={"email": "boss@agency.test", "name": "Boss", "password": "longpass1"})
    assert r.status_code == 200
    token = r.json()["token"]
    assert client.post("/api/auth/setup", json={"email": "x@y.test", "name": "X", "password": "longpass1"}).status_code in (400, 409)
    assert client.get("/api/sites").status_code == 401
    assert client.get("/api/sites").json()["code"] == "login_required"
    assert client.get("/api/sites", headers={"X-WAT-Session": token}).json() == [site1.id, site2.id]
    assert client.post("/api/auth/login", json={"email": "boss@agency.test", "password": "nope-nope"}).status_code == 401


def test_client_sees_only_own_site_and_is_read_only(mu_client):
    client, (site1, site2, c1, c2) = mu_client
    admin = client.post("/api/auth/setup", json={"email": "boss@agency.test", "name": "Boss", "password": "longpass1"}).json()["token"]
    h = {"X-WAT-Session": admin}
    r = client.post("/api/users", headers=h, json={"email": "c@client.test", "name": "C", "password": "clientpass1",
                                                    "role": "client", "site_ids": [site1.id]})
    assert r.status_code in (200, 201), r.text
    ct = client.post("/api/auth/login", json={"email": "c@client.test", "password": "clientpass1"}).json()["token"]
    ch = {"X-WAT-Session": ct}
    assert client.get("/api/sites", headers=ch).json() == [site1.id]
    assert client.get(f"/api/crawls/{c1.id}", headers=ch).status_code == 200
    assert client.get(f"/api/crawls/{c2.id}", headers=ch).status_code == 403
    assert client.delete(f"/api/crawls/{c1.id}", headers=ch).status_code == 403
    assert client.get("/api/settings", headers=ch).status_code == 403
    assert client.get("/api/users", headers=ch).status_code == 403


def test_team_can_read_settings_but_not_change_them_and_last_admin_stays(mu_client):
    client, _ = mu_client
    admin = client.post("/api/auth/setup", json={"email": "boss@agency.test", "name": "Boss", "password": "longpass1"}).json()
    h = {"X-WAT-Session": admin["token"]}
    client.post("/api/users", headers=h, json={"email": "t@agency.test", "name": "T", "password": "teampass1", "role": "team"})
    th = {"X-WAT-Session": client.post("/api/auth/login", json={"email": "t@agency.test", "password": "teampass1"}).json()["token"]}
    assert client.get("/api/settings", headers=th).status_code == 200
    assert client.put("/api/settings", headers=th).status_code == 403
    me = client.get("/api/auth/state", headers=h).json()["user"]
    assert client.delete(f"/api/users/{me['id']}", headers=h).status_code in (400, 409)


def test_deactivated_user_session_stops_working(mu_client):
    client, _ = mu_client
    admin = client.post("/api/auth/setup", json={"email": "boss@agency.test", "name": "Boss", "password": "longpass1"}).json()
    h = {"X-WAT-Session": admin["token"]}
    uid = client.post("/api/users", headers=h, json={"email": "t@agency.test", "name": "T", "password": "teampass1",
                                                      "role": "team"}).json()["id"]
    th = {"X-WAT-Session": client.post("/api/auth/login", json={"email": "t@agency.test", "password": "teampass1"}).json()["token"]}
    assert client.get("/api/sites", headers=th).status_code == 200
    assert client.patch(f"/api/users/{uid}", headers=h, json={"active": False}).status_code == 200
    assert client.get("/api/sites", headers=th).status_code == 401


# ---------------------------------------------------------------- checklist, history, compare

def test_checklist_marks_done_and_next_crawl_verifies(s):
    site = _site(s)
    issues = [("broken", "Broken links", "Critical", 9.0, ["https://example.co.uk/a"]),
              ("titles", "Missing titles", "Quick win", 5.0, []),
              ("speed", "Slow pages", "Strategic", 4.0, [])]
    c1 = _crawl(s, site, issues=issues)
    out = insights.checklist(s, site.id)
    assert [t["key"] for t in out["todo"]] == ["broken", "titles", "speed"]
    s.add(TaskStatus(site_id=site.id, issue_key="broken", title="Broken links", status="done", marked_crawl_id=c1.id,
                     marked_at=datetime.now(timezone.utc)))
    s.add(TaskStatus(site_id=site.id, issue_key="titles", title="Missing titles", status="done", marked_crawl_id=c1.id,
                     marked_at=datetime.now(timezone.utc)))
    s.commit()
    out = insights.checklist(s, site.id)
    assert {d["key"]: d["state"] for d in out["done"]} == {"broken": "waiting", "titles": "waiting"}
    assert [t["key"] for t in out["todo"]] == ["speed"]
    # The next crawl: broken links are gone, titles are still missing.
    _crawl(s, site, issues=issues[1:])
    out = insights.checklist(s, site.id)
    assert {d["key"]: d["state"] for d in out["done"]} == {"broken": "fixed", "titles": "still_there"}
    reopened = [t for t in out["todo"] if t["key"] == "titles"]
    assert reopened and reopened[0]["reopened"] is True


def test_traffic_weighting_moves_busy_page_problem_up(s):
    from db.models import GscData
    site = _site(s)
    c = _crawl(s, site, issues=[("a", "Quiet page problem", "Quick win", 5.0, ["https://example.co.uk/quiet"]),
                                ("b", "Busy page problem", "Quick win", 4.0, ["https://example.co.uk/busy"])])
    assert [i.key for i, _, _ in insights.ranked_issues(s, c.id)] == ["a", "b"]
    s.add(GscData(crawl_id=c.id, kind="ga4_pages", data=[{"url": "https://example.co.uk/busy", "views": 5000}]))
    s.commit()
    ranked = insights.ranked_issues(s, c.id)
    assert [i.key for i, _, _ in ranked] == ["b", "a"]
    assert ranked[0][2] == 5000


def test_compare_two_sites_side_by_side(s):
    a, b = _site(s, "mine.co.uk"), _site(s, "rival.co.uk")
    ca = _crawl(s, a, health=60, errors=["/x", "/y"])
    cb = _crawl(s, b, health=85)
    app = FastAPI()
    app.include_router(insights.router)
    app.dependency_overrides[insights.db] = lambda: s
    r = TestClient(app).get(f"/api/compare?crawl_ids={ca.id},{cb.id}")
    assert r.status_code == 200, r.text
    cols = r.json()["columns"]
    assert [c["health"] for c in cols] == [60, 85]
    assert [c["errors"] for c in cols] == [2, 0]
    assert r.json()["best"]["health"] == [1]  # column index of the healthiest site
    assert TestClient(app).get(f"/api/compare?crawl_ids={ca.id}").status_code == 400


# ---------------------------------------------------------------- alerts

class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=None):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        pass

    def login(self, u, p):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


def test_alert_on_health_drop_and_new_broken_links(s):
    site = _site(s)
    _crawl(s, site, health=80)
    c2 = _crawl(s, site, health=70, errors=["/gone"], issues=[("new", "New broken links", "Critical", 9, [])])
    appsettings.set_cache({"smtp_host": "smtp.test", "alert_emails": "owner@agency.test", "smtp_tls": False,
                           "whatsapp_provider": "meta", "whatsapp_token": "tok", "whatsapp_phone_id": "123",
                           "whatsapp_to": "+923001234567"})
    calls = []

    def post(url, **kw):
        calls.append((url, kw))
        return httpx.Response(200, json={"messages": [{"id": "x"}]})

    FakeSMTP.sent.clear()
    out = alerts.after_crawl(s, c2.id, post=post, smtp_factory=FakeSMTP)
    assert {o["channel"]: o["ok"] for o in out} == {"email": True, "whatsapp": True}
    body = FakeSMTP.sent[0].get_content()
    assert "80 to 70" in body and "/gone" in body and "New broken links" in body
    assert calls[0][0] == "https://graph.facebook.com/v21.0/123/messages"
    assert calls[0][1]["json"]["to"] == "923001234567"
    assert s.scalar(select(AlertLog).where(AlertLog.channel == "email")).ok is True


def test_no_alert_when_nothing_got_worse(s):
    site = _site(s)
    _crawl(s, site, health=80)
    c2 = _crawl(s, site, health=82)
    appsettings.set_cache({"smtp_host": "smtp.test", "alert_emails": "owner@agency.test"})
    assert alerts.build_alert(s, c2.id) is None


def test_whatsapp_error_is_reported_not_raised():
    appsettings.set_cache({"whatsapp_provider": "twilio", "whatsapp_token": "t", "twilio_account_sid": "AC1",
                           "whatsapp_from": "+14155238886", "whatsapp_to": "+447700900123"})
    ok, err = alerts.send_whatsapp("hi", post=lambda url, **kw: httpx.Response(401, json={"message": "Authenticate"}))
    assert ok is False and "401" in err and "Authenticate" in err


# ---------------------------------------------------------------- schedules

def test_due_schedule_queues_a_crawl_and_moves_next_run(s):
    site = _site(s)
    now = datetime(2026, 12, 10, 9, tzinfo=timezone.utc)
    site.settings = {"schedule": {"enabled": True, "every_days": 7, "preset": "quick",
                                  "next_run_at": (now - timedelta(minutes=1)).isoformat()}}
    s.commit()
    made = []

    def create(body, sess):
        made.append(body)
        return {"id": 99}

    assert automation.run_due(s, now, create=create) == [99]
    assert made[0].max_pages == 50
    nxt = datetime.fromisoformat(s.get(Site, site.id).settings["schedule"]["next_run_at"])
    assert nxt == now + timedelta(days=7)
    assert automation.run_due(s, now, create=create) == []


def test_busy_site_is_skipped(s):
    site = _site(s)
    now = datetime(2026, 12, 10, 9, tzinfo=timezone.utc)
    site.settings = {"schedule": {"enabled": True, "every_days": 1, "preset": "normal", "next_run_at": now.isoformat()}}
    s.add(Crawl(site_id=site.id, status="running", stats={}))
    s.commit()
    assert automation.run_due(s, now, create=lambda b, x: {"id": 1}) == []


# ---------------------------------------------------------------- AI fixes and WordPress

def _fix_site(s):
    site = _site(s, "plumb.co.uk", "Northwind Plumbing")
    c = _crawl(s, site, pages=[dict(url="https://plumb.co.uk/boilers/", status=200, indexable=True, title="Boilers",
                                    meta_description="", h1=["Boiler repair in Leeds"], word_count=200, depth=1, inlinks=2)])
    s.add(PageHtml(crawl_id=c.id, url="https://plumb.co.uk/boilers/", html=zlib.compress(HTML)))
    s.commit()
    return site, c


def _model(content):
    return lambda url, body: {"choices": [{"message": {"role": "assistant", "content": json.dumps(content)}}]}


def test_ai_fix_draft_used_when_valid(s):
    appsettings.set_cache({"ai_api_key": "k", "ai_api_url": "http://model.test/v1"})
    site, c = _fix_site(s)
    good = {"title": "Boiler Repair in Leeds | Northwind Plumbing",
            "meta_description": "Gas Safe registered engineers repair boilers and fix leaks across Leeds, arriving within two hours with a written quote before work starts."}
    out = ai_fixes.generate(s, c.id, post=_model(good))
    rows = {f.kind: f for f in s.scalars(select(AiFix).where(AiFix.url == "https://plumb.co.uk/boilers/"))}
    assert out["ai_used"] >= 2
    assert rows["meta_description"].source == "ai"
    assert rows["meta_description"].proposed == good["meta_description"]
    assert rows["meta_description"].status == "draft"


def test_ai_fix_with_dash_or_invented_number_falls_back_to_rules(s):
    appsettings.set_cache({"ai_api_key": "k", "ai_api_url": "http://model.test/v1"})
    site, c = _fix_site(s)
    bad = {"title": "Boiler Repair — Leeds | Northwind Plumbing",
           "meta_description": "Over 4,500 happy customers in Leeds trust our Gas Safe engineers to repair boilers and fix leaks fast, with a written quote first."}
    out = ai_fixes.generate(s, c.id, post=_model(bad))
    rows = {f.kind: f for f in s.scalars(select(AiFix).where(AiFix.url == "https://plumb.co.uk/boilers/"))}
    assert out["ai_rejected"] >= 1
    assert rows["meta_description"].source == "rules"
    assert "4,500" not in rows["meta_description"].proposed


def _wp_transport(store):
    def handler(req: httpx.Request):
        path = req.url.path
        if req.headers.get("authorization") is None:
            return httpx.Response(401)
        if path.endswith("/wp/v2/users/me"):
            return httpx.Response(200, json={"name": "Editor"})
        if path.endswith("/wp/v2/pages") and req.method == "GET":
            return httpx.Response(200, json=[{"id": 5, "link": "https://plumb.co.uk/boilers/"}])
        if path.endswith("/wp/v2/posts"):
            return httpx.Response(200, json=[])
        if path.endswith("/wp/v2/pages/5") and req.method == "POST":
            body = json.loads(req.content)
            store.append(body)
            meta = body.get("meta") or {}
            return httpx.Response(200, json={"id": 5, "meta": {"_yoast_wpseo_metadesc": meta.get("_yoast_wpseo_metadesc", "")}})
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_wordpress_push_title_and_meta():
    store = []
    wp = WordPress("https://plumb.co.uk", "editor", "abcd efgh ijkl", client=_wp_transport(store))
    assert wp.check() == (True, "Connected as Editor")
    ok, msg = wp.apply("https://plumb.co.uk/boilers/", "title", "Boiler Repair in Leeds")
    assert ok and store[-1] == {"title": "Boiler Repair in Leeds"}
    ok, msg = wp.apply("https://plumb.co.uk/boilers/", "meta_description", "New meta")
    assert ok and store[-1]["meta"]["_yoast_wpseo_metadesc"] == "New meta"
    ok, msg = wp.apply("https://plumb.co.uk/missing/", "title", "x")
    assert not ok and "not found" in msg
    ok, msg = wp.apply("https://plumb.co.uk/boilers/", "schema", "{}")
    assert not ok and "not pushed" in msg


def test_only_approved_fixes_are_pushed(s, monkeypatch):
    site, c = _fix_site(s)
    site.settings = {"wordpress": {"url": "https://plumb.co.uk", "user": "editor", "app_password": "abcd"}}
    s.add_all([AiFix(crawl_id=c.id, url="https://plumb.co.uk/boilers/", kind="title", current="Boilers",
                     proposed="Boiler Repair in Leeds", source="ai", status="approved"),
               AiFix(crawl_id=c.id, url="https://plumb.co.uk/boilers/", kind="meta_description", current="",
                     proposed="Draft only", source="ai", status="draft")])
    s.commit()
    store = []
    real = ai_fixes.wordpress_for
    monkeypatch.setattr(ai_fixes, "wordpress_for", lambda site, client=None: real(site, client=_wp_transport(store)))
    out = ai_fixes.push_fixes(c.id, ai_fixes.PushIn(), s)
    assert [r["ok"] for r in out["results"]] == [True]
    assert store == [{"title": "Boiler Repair in Leeds"}]
    assert {f.kind: f.status for f in s.scalars(select(AiFix))} == {"title": "pushed", "meta_description": "draft"}


# ---------------------------------------------------------------- AI visibility

def test_find_mention_rank_and_competitors():
    ans = "Top picks:\n1. Leeds Pipe Co (leedspipe.co.uk)\n2. Northwind Plumbing\n3. aireheat.com"
    m = visibility.find_mention(ans, "Northwind Plumbing", "northwind.co.uk")
    assert m["mentioned"] and m["rank"] == 2
    assert m["others"] == ["aireheat.com", "leedspipe.co.uk"]
    assert visibility.find_mention("Nothing relevant here", "Northwind Plumbing", "northwind.co.uk")["mentioned"] is False


def test_visibility_run_records_each_engine(s):
    site = _site(s, "northwind.co.uk", "Northwind Plumbing")
    appsettings.set_cache({"ai_api_key": "k", "ai_api_url": "http://model.test/v1", "serpapi_key": "sk"})

    def post(url, json=None, headers=None, timeout=None):
        return httpx.Response(200, json={"choices": [{"message": {"content": "Try northwind.co.uk or rival.com"}}]})

    def get(url, params=None, timeout=None):
        return httpx.Response(200, json={"organic_results": [{"position": 3, "link": "https://northwind.co.uk/"}]})

    vr = visibility.run(s, site, ["plumber leeds"], "Northwind Plumbing", post=post, get=get)
    by = {r["engine"]: r for r in vr.results}
    assert by["ai"]["mentioned"] is True and by["ai"]["others"] == ["rival.com"]
    assert by["google"]["mentioned"] is None and by["google"]["organic_position"] == 3


def test_visibility_needs_an_engine(s):
    site = _site(s)
    with pytest.raises(Exception):
        visibility.run(s, site, ["q"], "Brand")


# ---------------------------------------------------------------- AI tool calling

def test_chat_tool_loop_runs_tools_and_reports_sources(s):
    appsettings.set_cache({"ai_api_key": "k", "ai_api_url": "http://model.test/v1"})
    site = _site(s)
    c = _crawl(s, site, errors=["/gone", "/old"],
               issues=[("broken", "2 broken internal URLs", "Critical", 9.0, ["https://example.co.uk/gone", "https://example.co.uk/old"])])
    seen = []

    def post(url, body):
        seen.append(body)
        tool_msgs = [m for m in body["messages"] if m["role"] == "tool"]
        if not tool_msgs:
            return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": "1", "type": "function", "function": {"name": "get_issue", "arguments": '{"key": "broken"}'}},
                {"id": "2", "type": "function", "function": {"name": "list_pages", "arguments": '{"filter": "errors"}'}}]}}]}
        res = json.loads(tool_msgs[1]["content"])
        return {"choices": [{"message": {"role": "assistant",
                                         "content": f"Fix the {res['total']} broken URLs first, starting with /gone. It costs 950 visits."}}]}

    d = chat.CrawlData(s, c.id)
    text = chat.ai_answer(d, [chat.Msg(role="user", content="What should I fix first?")], post=post)
    assert text.startswith("Fix the 2 broken URLs")
    assert "tools" in seen[0] and seen[0]["tools"][0]["function"]["name"] == "get_summary"
    srcs = chat._ai_state.sources
    assert [x["tool"] for x in srcs] == ["get_issue", "list_pages"]
    assert srcs[0]["label"] == "Problem: 2 broken internal URLs"
    from api.grounding import data_numbers, ungrounded
    assert ungrounded(text, data_numbers(chat._ai_state.packed)) == ["950"]


def test_chat_falls_back_to_digest_when_tools_are_rejected(s):
    appsettings.set_cache({"ai_api_key": "k", "ai_api_url": "http://model.test/v1"})
    site = _site(s)
    c = _crawl(s, site)
    bodies = []

    def post(url, body):
        bodies.append(body)
        if "tools" in body:
            raise httpx.HTTPStatusError("bad", request=httpx.Request("POST", url),
                                        response=httpx.Response(400, json={"error": {"message": "tools not supported"}}))
        return {"choices": [{"message": {"role": "assistant", "content": "Answer from the digest."}}]}

    d = chat.CrawlData(s, c.id)
    assert chat.ai_answer(d, [chat.Msg(role="user", content="Summarise")], post=post) == "Answer from the digest."
    assert "tools" in bodies[0] and "tools" not in bodies[1]


def test_chat_tools_can_be_switched_off(s):
    appsettings.set_cache({"ai_api_key": "k", "ai_api_url": "http://model.test/v1", "ai_tools": False})
    site = _site(s)
    c = _crawl(s, site)
    bodies = []

    def post(url, body):
        bodies.append(body)
        return {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}

    chat.ai_answer(chat.CrawlData(s, c.id), [chat.Msg(role="user", content="hi")], post=post)
    assert len(bodies) == 1 and "tools" not in bodies[0]


def test_tool_errors_do_not_break_the_chat(s):
    site = _site(s)
    c = _crawl(s, site)
    d = chat.CrawlData(s, c.id)
    assert "error" in chat_tools.run_tool(d, "get_issue", {"key": "nope"})
    assert "error" in chat_tools.run_tool(d, "list_pages", {"filter": "drop table"})
    assert "error" in chat_tools.run_tool(d, "delete_everything", {})
    assert chat_tools.run_tool(d, "get_summary", {})["urls_crawled"] == 1


# ---------------------------------------------------------------- report branding and language

def test_report_uses_branding_and_roman_urdu(s):
    from reports.pdf import render_html
    site = _site(s)
    c = _crawl(s, site, issues=[("broken", "2 broken links", "Critical", 9.0, [])])
    appsettings.set_cache({"agency_name": "Acme SEO Agency", "brand_color": "#aa3300",
                           "logo_data_url": "data:image/png;base64,iVBORw0KGgo="})
    html = render_html(s, c.id, "ur")
    assert '<html lang="ur">' in html
    assert "Khulasa" in html and "Kaam ka plan" in html
    assert "Acme SEO Agency" in html and "--accent:#aa3300" in html
    assert 'src="data:image/png;base64,iVBORw0KGgo="' in html
    assert "2 broken links" in html  # problem titles stay as the checks wrote them
    en = render_html(s, c.id, "en")
    assert "<h2>Summary</h2>" in en and "Khulasa" not in en


def test_report_rejects_a_bad_logo_or_colour(s):
    from reports.pdf import branding
    appsettings.set_cache({"brand_color": "red;}</style><script>", "logo_data_url": "javascript:alert(1)"})
    b = branding("en")
    assert b["color"] == "#1f4fd1" and b["logo"] == ""
