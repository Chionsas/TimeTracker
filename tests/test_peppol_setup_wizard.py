"""Tests for the Peppol setup wizard admin routes."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

WIZARD = "/admin/peppol/setup-wizard"


def _bridge_reply(**body):
    return MagicMock(status_code=200, json=MagicMock(return_value=body))


def test_wizard_script_escapes_are_valid_javascript(admin_authenticated_client):
    page = admin_authenticated_client.get(WIZARD).get_data(as_text=True)
    # "/\\/$/" ends the regex early: the browser drops the whole script and
    # every button on the page is dead.
    assert r".replace(/\/$/, '')" in page
    assert r"/\\/$/" not in page
    assert r"join('\\n')" not in page


def test_wizard_suggests_the_configured_bridge(admin_authenticated_client, monkeypatch):
    monkeypatch.setenv("PEPPOL_ACCESS_POINT_URL", "http://172.24.131.2:8088/send")
    page = admin_authenticated_client.get(WIZARD).get_data(as_text=True)
    assert 'value="http://172.24.131.2:8088"' in page


def test_wizard_suggests_the_compose_service_by_default(admin_authenticated_client, monkeypatch):
    monkeypatch.delenv("PEPPOL_ACCESS_POINT_URL", raising=False)
    page = admin_authenticated_client.get(WIZARD).get_data(as_text=True)
    assert 'value="http://peppol-bridge:8088"' in page


def test_check_bridge_reaches_the_configured_private_address(admin_authenticated_client, monkeypatch):
    monkeypatch.setenv("PEPPOL_ACCESS_POINT_URL", "http://172.24.131.2:8088/send")
    with (
        patch("app.routes.admin.requests.get", return_value=_bridge_reply(ok=True, provider="peppyrus")) as get,
        patch("app.routes.admin.requests.post", return_value=_bridge_reply(ok=True)) as post,
    ):
        resp = admin_authenticated_client.post(
            f"{WIZARD}/check-bridge", json={"bridge_base_url": "http://172.24.131.2:8088"}
        )
    assert resp.status_code == 200
    assert resp.get_json()["health"]["provider"] == "peppyrus"
    assert get.call_args.args[0] == "http://172.24.131.2:8088/health"
    assert post.call_args.args[0] == "http://172.24.131.2:8088/test"


def test_check_bridge_refuses_other_private_addresses(admin_authenticated_client, monkeypatch):
    monkeypatch.setenv("PEPPOL_ACCESS_POINT_URL", "http://172.24.131.2:8088/send")
    with patch("app.routes.admin.requests.get") as get:
        for url in ("http://172.24.131.1:8080", "http://172.24.131.2:22", "http://169.254.169.254"):
            resp = admin_authenticated_client.post(f"{WIZARD}/check-bridge", json={"bridge_base_url": url})
            assert resp.status_code == 400, url
    get.assert_not_called()
