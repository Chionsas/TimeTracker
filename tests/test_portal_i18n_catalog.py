"""Signed-in client portal sessions can load the gettext() catalog.

The portal keeps its sessions inside the portal by redirecting every other
endpoint to its dashboard. /i18n/<locale>.js was not on the allowed list, so for a
signed-in client the catalog came back as the dashboard's HTML, the browser
refused to run it, and the portal's scripts (confirm dialog, toasts) stayed English.
"""

import pytest

from app import db
from app.models import User

pytestmark = [pytest.mark.integration]


@pytest.fixture(autouse=True)
def no_audit(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.fixture
def portal_client(app, test_client):
    test_client.portal_enabled = True
    test_client.portal_username = "portal-i18n"
    test_client.set_portal_password("password123")
    db.session.commit()
    return test_client


def assert_catalog(resp):
    assert resp.status_code == 200, resp.headers.get("Location")
    assert resp.mimetype == "application/javascript"
    assert b"window.i18n" in resp.data


def test_native_client_portal_session_loads_catalog(app, client, portal_client):
    with client.session_transaction() as sess:
        sess["client_portal_id"] = portal_client.id

    assert_catalog(client.get("/i18n/lt.js"))
    # Everything else outside the portal still sends the client back to it.
    resp = client.get("/dashboard", follow_redirects=False)
    assert resp.status_code in (302, 303)
    assert "/client-portal" in resp.headers.get("Location", "")


def test_portal_only_user_loads_catalog(app, client, user, test_client):
    User.query.filter_by(id=user.id).update(
        {"client_portal_enabled": True, "client_id": test_client.id, "portal_only": True}, synchronize_session=False
    )
    db.session.commit()
    username = User.query.get(user.id).username
    client.post("/login", data={"username": username, "password": "password123"}, follow_redirects=True)

    assert_catalog(client.get("/i18n/lt.js"))
    resp = client.get("/dashboard", follow_redirects=False)
    assert resp.status_code in (302, 303)


def test_locales_without_a_catalog_are_not_kept(app, client):
    from app.routes import i18n

    before = len(i18n._cache)
    for name in ("ab_Xyzq", "zz", "qq_Abcd"):
        assert client.get(f"/i18n/{name}.js").status_code == 200
    assert len(i18n._cache) == before
