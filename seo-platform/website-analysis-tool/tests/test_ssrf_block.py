"""SSRF block on crawl targets (crawler/ssrf.py + create_crawl wiring).

A crawl target that resolves to a loopback, private (RFC 1918),
link-local (169.254.0.0/16, including cloud metadata 169.254.169.254)
or unspecified address is refused before anything is fetched. DNS is
mocked by monkeypatching socket.getaddrinfo: no live resolution, no
live crawl. The create_crawl tests go through TestClient(api_main.app)
with an in-memory SQLite session and a stubbed Celery task.
"""
import socket
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import main as api_main  # noqa: E402
from crawler.ssrf import SSRFBlockedError, validate_crawl_target  # noqa: E402
from db.models import Base, Crawl, Link, Page, Site  # noqa: E402

TOKEN = "test-token-not-a-real-secret"

for _tbl in (Page.__table__, Link.__table__):
    for _idx in [i for i in _tbl.indexes if "md5" in str(i)]:
        _tbl.indexes.discard(_idx)

# hostname -> resolved addresses (as getaddrinfo would return them)
RESOLVES = {
    "example.com": ["93.184.216.34"],
    "93.184.216.34": ["93.184.216.34"],
    "public.example": ["8.8.8.8"],
    "8.8.8.8": ["8.8.8.8"],
    "mixed.example": ["93.184.216.34", "10.0.0.5"],
    "localhost": ["127.0.0.1"],
    "127.0.0.1": ["127.0.0.1"],
    "::1": ["::1"],
    "10.0.0.5": ["10.0.0.5"],
    "172.16.0.9": ["172.16.0.9"],
    "192.168.1.1": ["192.168.1.1"],
    "169.254.169.254": ["169.254.169.254"],
    "0.0.0.0": ["0.0.0.0"],
    "metadata.google.internal": ["169.254.169.254"],
    # Benchmarking range (RFC 2544): NOT in the blocked set. The sandbox
    # resolver maps ordinary public hostnames into 198.18.0.0/15, and
    # ipaddress.is_private would refuse them all; the explicit network
    # list in crawler/ssrf.py is what keeps public targets allowed.
    "benchmark.example": ["198.18.9.195"],
}


def _fake_getaddrinfo(host, port, *args, **kwargs):
    if host not in RESOLVES:
        raise socket.gaierror(f"Name or service not known: {host}")
    return [(socket.AF_INET6 if ":" in ip else socket.AF_INET,
             socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in RESOLVES[host]]


@pytest.fixture(autouse=True)
def _dns(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)


# ---------------- helper: validate_crawl_target ----------------

@pytest.mark.parametrize("url", [
    "https://example.com/",
    "https://public.example/page",
    "http://93.184.216.34/",
    "https://example.com:8443/",
    "https://benchmark.example/",  # 198.18.9.195: benchmarking range, not blocked
])
def test_public_target_allowed(url):
    validate_crawl_target(url)  # no raise


@pytest.mark.parametrize("url,blocked", [
    ("http://localhost/", "127.0.0.1"),
    ("http://localhost:8000/", "127.0.0.1"),
    ("http://127.0.0.1/", "127.0.0.1"),
    ("http://[::1]/", "::1"),
    ("http://10.0.0.5/", "10.0.0.5"),
    ("http://172.16.0.9/", "172.16.0.9"),
    ("http://192.168.1.1/", "192.168.1.1"),
    ("http://169.254.169.254/latest/meta-data/", "169.254.169.254"),
    ("http://metadata.google.internal/", "169.254.169.254"),
    ("http://0.0.0.0/", "0.0.0.0"),
])
def test_private_loopback_linklocal_metadata_denied(url, blocked):
    with pytest.raises(SSRFBlockedError) as exc:
        validate_crawl_target(url)
    assert blocked in str(exc.value)


def test_mixed_public_and_private_resolution_denied():
    # One bad address among the answers is enough: the host is refused.
    with pytest.raises(SSRFBlockedError) as exc:
        validate_crawl_target("https://mixed.example/")
    assert "10.0.0.5" in str(exc.value)


def test_allow_private_crawl_override_permits_private_targets(monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_CRAWL", "true")
    validate_crawl_target("http://127.0.0.1/")
    validate_crawl_target("http://169.254.169.254/")
    validate_crawl_target("http://192.168.1.1/")


@pytest.mark.parametrize("value", ["false", "0", "no", ""])
def test_override_off_by_default_and_by_value(monkeypatch, value):
    monkeypatch.setenv("ALLOW_PRIVATE_CRAWL", value)
    with pytest.raises(SSRFBlockedError):
        validate_crawl_target("http://127.0.0.1/")


def test_unresolvable_host_raises_gaierror_not_ssrf():
    with pytest.raises(socket.gaierror):
        validate_crawl_target("https://does-not-exist.invalid/")


def test_url_without_host_raises_value_error():
    with pytest.raises(ValueError):
        validate_crawl_target("not-a-url")


# ---------------- wiring: POST /api/crawls ----------------

@pytest.fixture
def api_client(monkeypatch):
    monkeypatch.setenv("WAT_API_TOKEN", TOKEN)
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng, expire_on_commit=False)()
    c = TestClient(api_main.app)
    c.app.dependency_overrides[api_main.db] = lambda: s

    class _FakeTask:
        def __init__(self):
            self.delayed = []

        def delay(self, crawl_id):
            self.delayed.append(crawl_id)

    import worker.tasks as worker_tasks
    fake = _FakeTask()
    monkeypatch.setattr(worker_tasks, "crawl_task", fake)
    return c, fake


def _create(c, url, **extra):
    body = {"url": url, "confirm_permission": True}
    body.update(extra)
    return c.post("/api/crawls", headers={"Authorization": f"Bearer {TOKEN}"}, json=body)


def test_create_crawl_refuses_loopback_target(api_client):
    c, fake = api_client
    r = _create(c, "http://127.0.0.1/")
    assert r.status_code == 400, r.text
    assert "127.0.0.1" in r.json()["detail"]
    assert fake.delayed == []


def test_create_crawl_refuses_metadata_target(api_client):
    c, fake = api_client
    r = _create(c, "http://169.254.169.254/latest/meta-data/")
    assert r.status_code == 400, r.text
    assert "169.254.169.254" in r.json()["detail"]
    assert fake.delayed == []


def test_create_crawl_allows_public_target(api_client):
    c, fake = api_client
    r = _create(c, "https://example.com/")
    assert r.status_code == 201, r.text
    assert fake.delayed == [r.json()["id"]]


def test_create_crawl_refuses_private_list_url(api_client):
    c, fake = api_client
    r = _create(c, "https://example.com/", list_urls=["https://example.com/a", "http://192.168.1.1/b"])
    assert r.status_code == 400, r.text
    assert "192.168.1.1" in r.json()["detail"]
    assert fake.delayed == []


def test_create_crawl_unresolvable_host_is_400_not_500(api_client):
    c, fake = api_client
    r = _create(c, "https://does-not-exist.invalid/")
    assert r.status_code == 400, r.text
    assert "Could not resolve" in r.json()["detail"]
    assert fake.delayed == []
