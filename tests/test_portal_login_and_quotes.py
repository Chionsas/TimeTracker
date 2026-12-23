"""Portal login is limited like the staff login and tells nothing about usernames; quotes past their date stay unaccepted."""

from datetime import date, timedelta

import pytest

from app import db
from app.models import Client, Quote, User


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


def _portal_client(name, username, language=None):
    client = Client(name=name)
    client.portal_enabled = True
    client.portal_username = username
    client.preferred_language = language
    client.set_portal_password("correct horse")
    db.session.add(client)
    db.session.commit()
    return client


@pytest.mark.routes
def test_login_link_session_is_the_same_for_any_username(app):
    default = app.config.get("BABEL_DEFAULT_LOCALE", "en")
    _portal_client("With Language", "withlang", language=default)
    _portal_client("No Language", "nolang")
    sessions = []
    for name in ("withlang", "nolang", "nobody"):
        browser = app.test_client()
        assert browser.get(f"/client-portal/login/{name}").status_code == 200
        with browser.session_transaction() as sess:
            sessions.append({k: v for k, v in sess.items() if k != "csrf_token"})
    assert sessions[0] == sessions[1] == sessions[2] == {}


@pytest.mark.routes
def test_portal_login_is_rate_limited(app):
    _portal_client("Limited", "limited")
    browser = app.test_client()
    statuses = [
        browser.post("/client-portal/login", data={"username": "limited", "password": f"guess {n}"}).status_code
        for n in range(8)
    ]
    assert statuses[0] == 200
    assert 429 in statuses


@pytest.mark.routes
@pytest.mark.parametrize("status", ["sent", "draft"])
def test_expired_quote_is_not_accepted(app, client, user, test_client, status):
    User.query.filter_by(id=user.id).update(
        {"client_portal_enabled": True, "client_id": test_client.id}, synchronize_session=False
    )
    quote = Quote(f"Q-{status}", test_client.id, "Offer", user.id, status=status,
                  valid_until=date.today() - timedelta(days=30))
    quote.visible_to_client = True
    db.session.add(quote)
    db.session.commit()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user.id)

    client.post(f"/client-portal/quotes/{quote.url_number}/accept")
    db.session.refresh(quote)
    assert quote.status == status
