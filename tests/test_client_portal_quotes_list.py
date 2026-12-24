"""The portal's quote list reads as its invoice list: the same table, status pills and View button."""

from datetime import date, timedelta

import pytest

from app import db
from app.models import Quote, User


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


def _quote(client, user, number, status="sent", valid_until=None):
    quote = Quote(
        quote_number=number,
        client_id=client.id,
        title=f"Quote {number}",
        created_by=user.id,
        status=status,
        visible_to_client=True,
        valid_until=valid_until,
    )
    db.session.add(quote)
    db.session.commit()
    return quote


@pytest.mark.routes
def test_each_quote_has_the_invoice_lists_view_button(portal_client, user, test_client):
    quote = _quote(test_client, user, "QUO-LIST-001")

    html = portal_client.get("/client-portal/quotes").get_data(as_text=True)

    view = f'href="/client-portal/quotes/{quote.url_number}"'
    assert html.count(view) == 2  # the number and the button
    assert "inline-flex items-center px-4 py-2 bg-primary" in html
    assert "fa-file-contract text-sm" in html


@pytest.mark.routes
def test_status_pills_carry_an_icon_as_on_invoices(portal_client, user, test_client):
    _quote(test_client, user, "QUO-LIST-002", status="accepted")
    _quote(test_client, user, "QUO-LIST-003", status="rejected")
    _quote(test_client, user, "QUO-LIST-004", status="sent")

    html = portal_client.get("/client-portal/quotes").get_data(as_text=True)

    assert "fa-check-circle" in html
    assert "fa-times-circle" in html
    assert "fa-clock" in html


@pytest.mark.routes
def test_an_expired_quote_shows_the_expired_pill(portal_client, user, test_client):
    _quote(test_client, user, "QUO-LIST-005", valid_until=date.today() - timedelta(days=1))

    html = portal_client.get("/client-portal/quotes").get_data(as_text=True)

    assert "rounded-full bg-red-100 text-red-700" in html
    assert "Expired" in html


@pytest.mark.routes
def test_without_quotes_the_page_says_so(portal_client):
    html = portal_client.get("/client-portal/quotes").get_data(as_text=True)

    assert "No quotes found." in html
    assert "<table" not in html
