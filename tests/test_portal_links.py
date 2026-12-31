"""PDFs and mails link the portal page of a document only when its client can open it there."""

import re
from datetime import date

import pytest

from app import db
from app.models import ClientPortalCustomization, Invoice, Quote, Settings
from app.utils.invoice_pdf_html import render_invoice_html
from app.utils.portal_links import portal_path


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.fixture
def portal_client(test_client):
    test_client.portal_enabled = True
    test_client.portal_username = "acme"
    test_client.set_portal_password("a-long-password")
    db.session.commit()
    return test_client


@pytest.fixture
def invoice(test_client, admin_user, project):
    invoice = Invoice(
        invoice_number="2026/7",
        project_id=project.id,
        client_name=test_client.name,
        client_id=test_client.id,
        due_date=date(2027, 1, 4),
        created_by=admin_user.id,
    )
    invoice.status = "sent"
    db.session.add(invoice)
    db.session.commit()
    return invoice


@pytest.fixture
def quote(test_client, admin_user):
    quote = Quote(quote_number="Q/7", client_id=test_client.id, title="Website", created_by=admin_user.id)
    db.session.add(quote)
    db.session.commit()
    return quote


def test_an_issued_invoice(portal_client, invoice):
    assert portal_path(invoice) == "/client-portal/invoices/2026-7"
    assert render_invoice_html("{{ portal_path }}", invoice, Settings.get_settings(), strict=True) == portal_path(
        invoice
    )


def test_no_portal_login_no_link(invoice, quote):
    quote.visible_to_client = True

    assert portal_path(invoice) == "" and portal_path(quote) == ""


def test_a_draft_only_in_the_mail_that_sends_it(portal_client, invoice, quote):
    invoice.status = "draft"

    assert portal_path(invoice) == "" and portal_path(quote) == ""
    assert portal_path(invoice, sending=True) == "/client-portal/invoices/2026-7"
    assert portal_path(quote, sending=True) == "/client-portal/quotes/Q-7"


def test_a_quote_waiting_for_approval_has_none(portal_client, quote):
    quote.requires_approval = True

    assert portal_path(quote, sending=True) == ""


def test_a_cancelled_invoice_has_none(portal_client, invoice):
    invoice.status = "cancelled"

    assert portal_path(invoice, sending=True) == ""


def test_a_section_switched_off_has_none(portal_client, invoice, quote):
    quote.visible_to_client = True
    db.session.add(ClientPortalCustomization(client_id=portal_client.id, show_invoices=False))
    db.session.commit()

    assert portal_path(invoice) == ""
    assert portal_path(quote) == "/client-portal/quotes/Q-7"


@pytest.mark.routes
def test_the_link_opens_the_document(client, portal_client, invoice, quote):
    quote.visible_to_client = True
    db.session.commit()
    with client.session_transaction() as session:
        session["client_portal_id"] = portal_client.id

    for document in (invoice, quote):
        assert client.get(portal_path(document)).status_code == 200


def test_the_mail_links_it(app, portal_client, invoice, monkeypatch):
    from app.utils import email

    monkeypatch.setattr("app.utils.pdf_generator.InvoicePDFGenerator.generate_pdf", lambda self: b"%PDF-1.4")
    with app.test_request_context():
        html = email._build_invoice_email_payload(invoice)[1]

    assert re.search(r'href="https?://[^/"]+/client-portal/invoices/2026-7">Pay Online</a>', html)
