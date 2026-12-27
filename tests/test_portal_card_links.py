"""The portal's number cards (dashboard, reports) open the section their figure sums up."""

import re

import pytest

from app import db
from app.models import ClientPortalCustomization

pytestmark = [pytest.mark.integration]

TIME = "/client-portal/time-entries"
INVOICES = "/client-portal/invoices"
CARDS = {
    "/client-portal/dashboard": ["/client-portal/projects", TIME, INVOICES, f"{INVOICES}?status=unpaid"],
    "/client-portal/reports": [TIME, INVOICES, f"{INVOICES}?status=paid", f"{INVOICES}?status=unpaid"],
}


@pytest.fixture(autouse=True)
def no_audit(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.fixture
def portal_session(client, test_client):
    test_client.portal_enabled = True
    test_client.portal_username = "portal-cards"
    test_client.set_portal_password("password123")
    db.session.commit()
    with client.session_transaction() as sess:
        sess["client_portal_id"] = test_client.id
    return client


def card_links(portal_session, path):
    resp = portal_session.get(path)
    assert resp.status_code == 200
    return re.findall(r'<a href="([^"]+)" class="bg-gradient-to-br ', resp.get_data(as_text=True))


@pytest.mark.parametrize("path", list(CARDS))
def test_cards_open_their_section(portal_session, path):
    links = card_links(portal_session, path)
    assert links == CARDS[path]
    for link in links:
        assert portal_session.get(link).status_code == 200


def test_reports_cards_do_not_link_to_hidden_sections(portal_session, test_client):
    db.session.add(ClientPortalCustomization(client_id=test_client.id, show_invoices=False))
    db.session.commit()
    assert card_links(portal_session, "/client-portal/reports") == [TIME]
