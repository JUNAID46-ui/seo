"""Tamper-proofing: the shipped WAT docker-compose.yml hardens every
service it can (read-only rootfs, dropped capabilities, no-new-privileges,
tmpfs for the paths each service genuinely writes). Pure YAML assertions
on the tree's own compose file — no Docker, no live services.

The full-platform compose (docker-compose.full-platform.yml, outside this
tree) carries the same hardening on its wat-* services and was checked the
same way by hand/YAML parse; see the patch README audit table.
"""

from pathlib import Path

import pytest
import yaml

COMPOSE = yaml.safe_load((Path(__file__).resolve().parent.parent / "docker-compose.yml").read_text())
SERVICES = COMPOSE["services"]

# App services: full hardening (bind unprivileged ports, no setuid helpers,
# Chromium already runs --no-sandbox, so no cap is needed anywhere).
FULLY_HARDENED = ("api", "worker", "wat-beat", "dashboard")
# Infra services: read-only + tmpfs, but no cap_drop / security_opt on
# postgres — its entrypoint chowns the data dir and drops to the postgres
# user (needs CAP_CHOWN / CAP_SETUID / CAP_SETGID). Redis is fully hardened.
READ_ONLY_ONLY = ("postgres",)


def test_no_privileged_mode_anywhere():
    for name, svc in SERVICES.items():
        assert svc.get("privileged") is not True, f"{name} runs privileged"


def test_no_cap_sys_admin_added():
    for name, svc in SERVICES.items():
        assert "CAP_SYS_ADMIN" not in (svc.get("cap_add") or []), (
            f"{name} adds CAP_SYS_ADMIN — Chromium runs --no-sandbox, "
            "so this cap must never be needed"
        )
        assert (svc.get("cap_add") or []) == [], f"{name} adds capabilities: {svc.get('cap_add')}"


@pytest.mark.parametrize("name", FULLY_HARDENED)
def test_app_services_fully_hardened(name):
    svc = SERVICES[name]
    assert svc.get("read_only") is True, f"{name} is not read_only"
    assert svc.get("cap_drop") == ["ALL"], f"{name} does not drop ALL caps"
    assert "no-new-privileges:true" in (svc.get("security_opt") or []), (
        f"{name} lacks no-new-privileges"
    )


@pytest.mark.parametrize("name", FULLY_HARDENED + READ_ONLY_ONLY + ("redis",))
def test_hardened_services_are_read_only(name):
    assert SERVICES[name].get("read_only") is True, f"{name} is not read_only"


def test_api_and_worker_have_playwright_tmpfs():
    # Chromium temp profile + shared memory live in /tmp because
    # --disable-dev-shm-usage is passed (crawler/engine.py:378).
    for name in ("api", "worker", "wat-beat"):
        tmpfs = SERVICES[name].get("tmpfs") or []
        assert any(str(m).startswith("/tmp:") for m in tmpfs), f"{name} has no /tmp tmpfs"
        assert any("noexec" in str(m) for m in tmpfs), f"{name} /tmp tmpfs lacks noexec"


def test_dashboard_has_next_cache_tmpfs():
    tmpfs = SERVICES["dashboard"].get("tmpfs") or []
    assert any(str(m).startswith("/app/.next/cache:") for m in tmpfs), (
        "dashboard has no .next/cache tmpfs"
    )


def test_postgres_has_socket_and_tmp_tmpfs():
    tmpfs = SERVICES["postgres"].get("tmpfs") or []
    assert any(str(m).startswith("/var/run/postgresql:") for m in tmpfs), (
        "postgres has no /var/run/postgresql tmpfs for its socket/pid"
    )
    assert any(str(m).startswith("/tmp:") for m in tmpfs), "postgres has no /tmp tmpfs"


def test_postgres_data_still_on_named_volume():
    volumes = SERVICES["postgres"].get("volumes") or []
    assert any("pgdata" in str(v) for v in volumes), "postgres data volume lost"
