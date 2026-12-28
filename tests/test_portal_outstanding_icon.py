"""The client portal's "Outstanding" card warns only when something is unpaid.

With every invoice paid, the dashboard and reports cards showed 0,00 under a
warning triangle; they now show a check instead.
"""

import pytest
from flask import render_template

from app import db

pytestmark = [pytest.mark.integration]

WARNING = "fa-exclamation-triangle"
PAID = "fa-check-circle"


@pytest.fixture(autouse=True)
def no_audit(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.fixture
def portal_session(client, test_client):
    test_client.portal_enabled = True
    test_client.portal_username = "portal-outstanding"
    test_client.set_portal_password("password123")
    db.session.commit()
    with client.session_transaction() as sess:
        sess["client_portal_id"] = test_client.id
    return client


def render_stats(app, unpaid):
    with app.test_request_context():
        return render_template(
            "client_portal/widgets/stats.html",
            portal_sections={"projects": False, "time_entries": False, "invoices": True},
            total_projects=0,
            total_hours=0,
            total_invoices=1,
            unpaid_by_currency={"EUR": {"unpaid": unpaid}},
            display_currency="EUR",
        )


def test_stats_card_warns_when_unpaid(app):
    html = render_stats(app, 600)
    assert WARNING in html and PAID not in html


def test_stats_card_shows_check_when_all_paid(app):
    html = render_stats(app, 0)
    assert PAID in html and WARNING not in html


@pytest.mark.parametrize("path", ["/client-portal/dashboard", "/client-portal/reports"])
def test_pages_without_unpaid_invoices_show_check(portal_session, path):
    resp = portal_session.get(path)
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert PAID in html and WARNING not in html
