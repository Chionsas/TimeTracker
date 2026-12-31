"""The invoice page in the portal shows the lines as the PDF prints them."""

import re
from datetime import date
from decimal import Decimal

import pytest

from app import db
from app.models import Expense, Invoice, InvoiceItem, User


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.mark.routes
def test_what_follows_the_first_line_is_smaller_under_it(app, client, user, project):
    invoice = Invoice(
        invoice_number="A-1",
        project_id=project.id,
        client_id=project.client_id,
        client_name="Client",
        due_date=date(2026, 12, 17),
        created_by=user.id,
    )
    invoice.status = "issued"
    db.session.add(invoice)
    db.session.flush()
    db.session.add(InvoiceItem(invoice_id=invoice.id, description="Work\n<b>One</b>\nTwo", quantity=1, unit_price=1))
    db.session.add(InvoiceItem(invoice_id=invoice.id, description="Plain", quantity=1, unit_price=1))
    expense = Expense(
        user_id=user.id,
        title="Server",
        category="other",
        amount=Decimal("9.67"),
        expense_date=date(2026, 12, 12),
        description="2026-12-12 – 2027-01-12",
    )
    db.session.add(expense)
    expense.mark_as_invoiced(invoice.id)
    db.session.commit()
    User.query.filter_by(id=user.id).update(
        {"client_portal_enabled": True, "client_id": project.client_id}, synchronize_session=False
    )
    db.session.commit()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user.id)

    html = client.get("/client-portal/invoices/A-1").get_data(as_text=True)
    small = re.findall(r'<div class="text-sm [^"]*whitespace-pre-line">([^<]*)</div>', html)
    assert small == ["&lt;b&gt;One&lt;/b&gt;\nTwo", "2026-12-12 – 2027-01-12"]
    assert all(f"<div>{first}</div>" in html for first in ("Work", "Plain", "Server"))
