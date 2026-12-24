"""The client downloads the PDF of a quote shown to them, and of no other."""

from unittest.mock import patch

import pytest

from app import db
from app.models import Client, Quote


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


def _quote(test_client, admin_user, visible=True, client_id=None):
    quote = Quote(
        quote_number=Quote.generate_quote_number(),
        client_id=client_id or test_client.id,
        title="Portal Quote",
        created_by=admin_user.id,
        status="sent",
    )
    quote.visible_to_client = visible
    db.session.add(quote)
    db.session.commit()
    return quote


def _as_client(test_client):
    return patch(
        "app.routes.client_portal.check_client_portal_access", return_value=db.session.get(Client, test_client.id)
    )


def test_the_client_downloads_a_shown_quote(client, test_client, admin_user):
    quote = _quote(test_client, admin_user)

    with _as_client(test_client):
        response = client.get(f"/client-portal/quotes/{quote.url_number}/pdf")

    assert response.status_code == 200
    assert response.mimetype == "application/pdf"
    assert response.data.startswith(b"%PDF")
    assert f"{quote.url_number}.pdf" in response.headers["Content-Disposition"]


def test_the_quote_page_links_the_pdf(client, test_client, admin_user):
    quote = _quote(test_client, admin_user)

    with _as_client(test_client):
        page = client.get(f"/client-portal/quotes/{quote.url_number}").get_data(as_text=True)

    assert f'href="/client-portal/quotes/{quote.url_number}/pdf"' in page


def test_a_hidden_quote_has_no_pdf(client, test_client, admin_user):
    quote = _quote(test_client, admin_user, visible=False)

    with _as_client(test_client):
        assert client.get(f"/client-portal/quotes/{quote.url_number}/pdf").status_code == 404


def test_another_clients_quote_has_no_pdf(client, test_client, admin_user):
    other = Client(name="Other Client")
    db.session.add(other)
    db.session.commit()
    quote = _quote(test_client, admin_user, client_id=other.id)

    with _as_client(test_client):
        assert client.get(f"/client-portal/quotes/{quote.url_number}/pdf").status_code == 404


def test_a_row_id_names_no_pdf(client, test_client, admin_user):
    quote = _quote(test_client, admin_user)

    with _as_client(test_client):
        response = client.get(f"/client-portal/quotes/{quote.id}/pdf")

    assert response.status_code != 200 or not response.data.startswith(b"%PDF")
