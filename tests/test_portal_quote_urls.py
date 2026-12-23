"""Portal quote pages are named by the number the client sees, not the row id."""

import pytest

from app import db
from app.models import Client, Quote, User
from app.models.client_notification import ClientNotification
from app.services.client_notification_service import ClientNotificationService


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.fixture
def portal_client(app, client, user, test_client):
    User.query.filter_by(id=user.id).update(
        {"client_portal_enabled": True, "client_id": test_client.id}, synchronize_session=False
    )
    db.session.commit()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user.id)
    return client


def _quote(client, user, number, visible=True, status="sent"):
    quote = Quote(
        quote_number=number,
        client_id=client.id,
        title=f"Quote {number}",
        created_by=user.id,
        status=status,
        visible_to_client=visible,
    )
    db.session.add(quote)
    db.session.commit()
    return quote


@pytest.mark.routes
def test_quote_pages_are_named_by_the_number_the_client_sees(portal_client, user, test_client):
    quote = _quote(test_client, user, "C6S-20261224-001")

    page = portal_client.get("/client-portal/quotes/C6S-20261224-001")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "/client-portal/quotes/C6S-20261224-001/reject" in html
    assert f"/client-portal/quotes/{quote.id}" not in html

    listing = portal_client.get("/client-portal/quotes").get_data(as_text=True)
    assert 'href="/client-portal/quotes/C6S-20261224-001"' in listing


@pytest.mark.routes
def test_a_slash_in_the_number_is_a_dash_in_the_url(portal_client, user, test_client):
    quote = _quote(test_client, user, "Q/2026/7")
    assert quote.url_number == "Q-2026-7"

    assert portal_client.get("/client-portal/quotes/Q-2026-7").status_code == 200


@pytest.mark.routes
def test_a_row_id_goes_to_the_list_without_being_looked_up(portal_client, user, test_client):
    quote = _quote(test_client, user, "C6S-20261224-002")

    for row_id in (quote.id, 999999):
        response = portal_client.get(f"/client-portal/quotes/{row_id}")
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/client-portal/quotes")


@pytest.mark.routes
def test_another_clients_or_a_hidden_quote_is_not_found(portal_client, user, test_client):
    other = Client(name="Other Quote Client")
    db.session.add(other)
    db.session.commit()
    _quote(other, user, "OTHER-001")
    _quote(test_client, user, "HIDDEN-001", visible=False)

    assert portal_client.get("/client-portal/quotes/OTHER-001").status_code == 404
    assert portal_client.get("/client-portal/quotes/HIDDEN-001").status_code == 404


@pytest.mark.routes
def test_a_quote_is_rejected_by_its_number(portal_client, user, test_client):
    quote = _quote(test_client, user, "C6S-20261224-003")

    response = portal_client.post("/client-portal/quotes/C6S-20261224-003/reject", data={"reason": "No"})

    assert response.status_code in (302, 303)
    db.session.refresh(quote)
    assert quote.status == "rejected"
    # rejected once, the page itself says so: a second try comes back to it by number
    again = portal_client.post("/client-portal/quotes/C6S-20261224-003/reject", data={"reason": "No"})
    assert again.headers["Location"].endswith("/client-portal/quotes/C6S-20261224-003")


@pytest.mark.routes
def test_the_new_quote_notification_links_the_number(app, portal_client, user, test_client):
    quote = _quote(test_client, user, "C6S 20261224/004")

    ClientNotificationService().notify_quote_available(quote.id, test_client.id)

    notification = ClientNotification.query.filter_by(client_id=test_client.id).one()
    assert notification.link_url == "/client-portal/quotes/C6S%2020261224-004"
    # and opening that quote marks it read
    portal_client.get("/client-portal/quotes/C6S 20261224-004")
    db.session.refresh(notification)
    assert notification.is_read
