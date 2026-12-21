"""Portal invoice pages are named by the number the client sees, not the row id."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import db
from app.models import Client, Invoice, Project, User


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


def _invoice(client, user, number, printed=None, status="sent"):
    project = Project.query.filter_by(client_id=client.id).first()
    if project is None:
        project = Project(name=f"Project {client.name}", client_id=client.id)
        db.session.add(project)
        db.session.flush()
    invoice = Invoice(
        invoice_number=number,
        project_id=project.id,
        client_name=client.name,
        client_id=client.id,
        due_date=date.today() + timedelta(days=30),
        created_by=user.id,
        total_amount=Decimal("100.00"),
    )
    invoice.printed_number = printed
    invoice.status = status
    db.session.add(invoice)
    db.session.commit()
    return invoice


@pytest.mark.routes
def test_invoice_pages_are_named_by_the_number_the_client_sees(app, portal_client, user, test_client):
    invoice = _invoice(test_client, user, "ACME-0017", printed="2MM-003")

    page = portal_client.get("/client-portal/invoices/2MM-003")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "/client-portal/invoices/2MM-003/pdf" in html
    assert f"/client-portal/invoices/{invoice.id}" not in html

    listing = portal_client.get("/client-portal/invoices").get_data(as_text=True)
    assert 'href="/client-portal/invoices/2MM-003"' in listing

    pdf = portal_client.get("/client-portal/invoices/2MM-003/pdf")
    assert pdf.status_code == 200
    assert "2MM-003.pdf" in pdf.headers.get("Content-Disposition", "")


@pytest.mark.routes
def test_row_ids_lead_to_the_list_whoever_owns_them(app, portal_client, user, test_client):
    mine = _invoice(test_client, user, "2MM-004")
    other = Client(name="Other Client")
    db.session.add(other)
    db.session.commit()
    theirs = _invoice(other, user, "IMPRO-00004")

    # Old links by row id: the client's own, another client's and a missing one answer alike.
    for row_id in (mine.id, theirs.id, 999999):
        for suffix in ("", "/pdf"):
            response = portal_client.get(f"/client-portal/invoices/{row_id}{suffix}")
            assert response.status_code == 302
            assert response.headers["Location"].endswith("/client-portal/invoices")


@pytest.mark.routes
def test_another_clients_invoice_is_not_found_by_number_or_id(app, portal_client, user, test_client):
    other = Client(name="Other Client")
    db.session.add(other)
    db.session.commit()
    _invoice(other, user, "IMPRO-00005")

    assert portal_client.get("/client-portal/invoices/IMPRO-00005").status_code == 404
    assert portal_client.get("/client-portal/invoices/IMPRO-00005/pdf").status_code == 404


@pytest.mark.routes
def test_a_shared_printed_number_opens_the_newest(app, portal_client, user, test_client):
    _invoice(test_client, user, "INV-A", printed="2MM-005")
    newer = _invoice(test_client, user, "INV-B", printed="2MM-005")

    assert portal_client.get("/client-portal/invoices/2MM-005").status_code == 200
    with app.test_request_context():
        from app.routes.client_portal import get_client_invoice_or_404

        assert get_client_invoice_or_404(test_client, "2MM-005").id == newer.id


def test_new_invoice_notification_links_by_number(app, user, test_client):
    from app.models.client_notification import ClientNotification
    from app.services.client_notification_service import ClientNotificationService

    invoice = _invoice(test_client, user, "2MM-006")
    ClientNotificationService().notify_invoice_created(invoice.id, test_client.id)
    notification = (
        ClientNotification.query.filter_by(client_id=test_client.id).order_by(ClientNotification.id.desc()).first()
    )
    assert notification.link_url == "/client-portal/invoices/2MM-006"


@pytest.mark.routes
def test_a_slash_in_the_number_becomes_a_dash_in_the_url(app, portal_client, user, test_client):
    invoice = _invoice(test_client, user, "INV-SLASH", printed="2026/001")
    assert invoice.url_number == "2026-001"

    page = portal_client.get("/client-portal/invoices/2026-001")
    assert page.status_code == 200
    assert "/client-portal/invoices/2026-001/pdf" in page.get_data(as_text=True)
    assert 'href="/client-portal/invoices/2026-001"' in portal_client.get("/client-portal/invoices").get_data(
        as_text=True
    )


@pytest.mark.routes
@pytest.mark.parametrize("status", ["draft", "cancelled"])
def test_only_issued_invoices_are_in_the_portal(app, portal_client, user, test_client, status):
    _invoice(test_client, user, "2MM-008", status=status)

    assert "2MM-008" not in portal_client.get("/client-portal/invoices").get_data(as_text=True)
    assert "2MM-008" not in portal_client.get("/client-portal/dashboard").get_data(as_text=True)
    for suffix in ("", "/pdf", "/pay", "/checkout"):
        assert portal_client.get(f"/client-portal/invoices/2MM-008{suffix}").status_code == 404


@pytest.mark.routes
def test_a_reissued_number_opens_the_invoice_in_force(app, portal_client, user, test_client):
    """Cancel and reissue: the draft carries the cancelled invoice's printed number."""
    cancelled = _invoice(test_client, user, "INV-1", printed="2MM-009", status="cancelled")
    reissue = _invoice(test_client, user, "INV-2", printed="2MM-009", status="draft")
    assert portal_client.get("/client-portal/invoices/2MM-009").status_code == 404

    reissue.status = "sent"
    reissue.total_amount = Decimal("250.00")
    db.session.commit()
    page = portal_client.get("/client-portal/invoices/2MM-009").get_data(as_text=True)
    assert "250" in page
    listing = portal_client.get("/client-portal/invoices").get_data(as_text=True)
    assert listing.count('href="/client-portal/invoices/2MM-009"') >= 1
    assert cancelled.status == "cancelled"
