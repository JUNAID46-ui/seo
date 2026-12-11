"""Test-suite environment.

The app has no default database password (config.py: DATABASE_URL is
required), so importing config without DATABASE_URL fails fast. The
suite runs with SKIP_DB_TESTS=1 and never opens a real Postgres
connection; this dummy URL only lets the Settings object build. It is
not a real credential and nothing in the suite connects to it. An
operator-provided DATABASE_URL (already in the environment) is kept.
"""
import os

os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg://wat-test:wat-test@localhost:5432/wat-test"
)
# Dashboard settings and user accounts live in the database. The suite
# never connects to one behind a test's back: settings come from .env /
# monkeypatched config.settings, and multi-user mode is off unless a test
# switches it on (tests/test_users_auth.py).
os.environ["WAT_DB_SETTINGS"] = "off"
os.environ["WAT_MULTI_USER"] = "off"


# ---------------------------------------------------------------------------
# Hermetic network
#
# Several checks (image / exposed-file probes, the SSRF guard, the crawler)
# resolve and contact real hosts. Without this guard ~25 tests quietly sent
# requests to real client sites (and example.com) and only passed because
# the code tolerates network errors. That made the suite slower, dependent
# on third-party uptime, and it hit customers' live websites from CI.
# Every test passes with DNS refused, so refuse it: lookups of anything but
# loopback / IP literals raise socket.gaierror, which the code under test
# already treats as "host unreachable". Set WAT_TESTS_ALLOW_NETWORK=1 to
# switch the guard off for a deliberate live run.
# ---------------------------------------------------------------------------
import ipaddress
import socket

if os.environ.get("WAT_TESTS_ALLOW_NETWORK") != "1":
    # An HTTP(S) proxy resolves hostnames itself, so a client sending
    # through one never calls getaddrinfo for the target and slips past
    # the guard below. Drop the proxy settings so every request resolves
    # locally and is refused.
    for _var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(_var, None)
    _real_getaddrinfo = socket.getaddrinfo
    _LOCAL_NAMES = {None, "", "localhost", "testserver"}

    def _hermetic_getaddrinfo(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name in _LOCAL_NAMES:
            return _real_getaddrinfo(host, *args, **kwargs)
        try:
            ipaddress.ip_address(str(name).strip("[]"))
            return _real_getaddrinfo(host, *args, **kwargs)
        except ValueError:
            raise socket.gaierror(socket.EAI_NONAME, f"DNS lookup of {name!r} blocked in tests")

    socket.getaddrinfo = _hermetic_getaddrinfo
