"""An invoice's cents add up, and its status follows its payments and credit notes."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import db
from app.models import Expense, Invoice, InvoiceItem, Payment, Project
from app.services import InvoiceService
from app.services.credit_note_service import CreditNoteService
from app.services.payment_service import PaymentService


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


def _invoice(test_client, user, lines, status="sent", tax_rate="21", **fields):
    project = Project.query.filter_by(client_id=test_client.id).first()
    if project is None:
        project = Project(name="Work", client_id=test_client.id)
        db.session.add(project)
        db.session.flush()
    invoice = Invoice(
        invoice_number=f"SET-{Invoice.query.count() + 1}",
        project_id=project.id,
        client_name=test_client.name,
        client_id=test_client.id,
        due_date=date.today() + timedelta(days=30),
        created_by=user.id,
    )
    invoice.status = status
    invoice.tax_rate = Decimal(tax_rate)
    for name, value in fields.items():
        setattr(invoice, name, value)
    db.session.add(invoice)
    db.session.flush()
    for quantity, price in lines:
        db.session.add(InvoiceItem(invoice.id, "Work", Decimal(quantity), Decimal(price)))
    db.session.flush()
    invoice.calculate_totals()
    db.session.commit()
    return invoice


def _reload(invoice):
    invoice_id = invoice.id
    db.session.expire_all()
    return db.session.get(Invoice, invoice_id)


def _pay(invoice, user, amount, **kw):
    result = PaymentService().create_payment(
        invoice_id=invoice.id,
        amount=Decimal(amount),
        payment_date=date.today(),
        received_by=user.id,
        currency="EUR",
        method=kw.pop("method", "bank_transfer"),
        status="completed",
        **kw,
    )
    assert result["success"], result
    return result["payment"]


# --- cents ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "lines, shown, subtotal, tax, total",
    [
        # 0.33 h at 42.50 is 14.025 a line
        ([("0.33", "42.50")] * 3, ["14.03"] * 3, "42.09", "8.84", "50.93"),
        ([("0.25", "42.50"), ("1.25", "42.50")], ["10.63", "53.13"], "63.76", "13.39", "77.15"),
        # 21% of 42.50 is 8.925: a half cent goes up
        ([("1", "42.50")], ["42.50"], "42.50", "8.93", "51.43"),
        ([("1", "112.50")], ["112.50"], "112.50", "23.63", "136.13"),
    ],
)
def test_lines_subtotal_tax_and_total_add_up(app, user, test_client, lines, shown, subtotal, tax, total):
    invoice = _reload(_invoice(test_client, user, lines, status="draft"))
    line_totals = [item.total_amount for item in invoice.items.order_by(InvoiceItem.id)]
    assert [str(amount) for amount in line_totals] == shown
    assert sum(line_totals) == invoice.subtotal == Decimal(subtotal)
    assert invoice.tax_amount == Decimal(tax)
    assert invoice.subtotal + invoice.tax_amount == invoice.total_amount == Decimal(total)


def test_issuing_totals_the_lines_as_they_are(app, user, test_client):
    """An expense changed on its own page leaves the draft's totals as they were."""
    invoice = _invoice(test_client, user, [("1", "100.00")], status="draft")
    expense = Expense(user.id, "Train", "travel", Decimal("100.00"), date.today())
    expense.invoice_id = invoice.id
    db.session.add(expense)
    db.session.commit()
    invoice.calculate_totals()
    db.session.commit()
    assert invoice.total_amount == Decimal("242.00")

    expense.amount = Decimal("200.00")
    db.session.commit()
    assert _reload(invoice).total_amount == Decimal("242.00")  # stale, as the expense page leaves it

    result = InvoiceService().transition_status(invoice, "sent", actor_id=user.id)
    db.session.commit()
    assert result["success"]
    assert _reload(invoice).total_amount == Decimal("363.00")


# --- payments ---------------------------------------------------------------------------------------------


def test_refund_of_the_only_payment_reopens_the_invoice(app, user, test_client):
    invoice = _invoice(test_client, user, [("10", "100.00")])
    payment = _pay(invoice, user, "1210.00")
    assert _reload(invoice).status == "paid"

    assert PaymentService().update_payment(payment.id, user.id, status="refunded")["success"]
    invoice = _reload(invoice)
    assert (invoice.status, invoice.payment_status, invoice.amount_paid) == ("sent", "unpaid", Decimal("0"))


def test_marking_paid_by_hand_is_a_payment_in_the_ledger(app, user, test_client):
    invoice = _invoice(test_client, user, [("10", "100.00")])
    _pay(invoice, user, "210.00")
    assert InvoiceService().transition_status(invoice, "paid", actor_id=user.id)["success"]
    db.session.commit()
    invoice = _reload(invoice)
    amounts = sorted(p.amount for p in Payment.query.filter_by(invoice_id=invoice.id))
    assert amounts == [Decimal("210.00"), Decimal("1000.00")]
    assert (invoice.status, invoice.payment_status, invoice.amount_paid) == ("paid", "fully_paid", Decimal("1210.00"))

    # The client pays online after all: both payments count
    _pay(invoice, user, "1210.00", method="mollie", gateway_transaction_id="tr_late")
    invoice = _reload(invoice)
    assert (invoice.status, invoice.payment_status, invoice.amount_paid) == ("paid", "overpaid", Decimal("2420.00"))

    # And a mark by mistake is undone by deleting its payment
    for payment in Payment.query.filter_by(invoice_id=invoice.id).all():
        if payment.amount != Decimal("210.00"):
            assert PaymentService().delete_payment(payment.id, user.id)["success"]
    invoice = _reload(invoice)
    assert (invoice.status, invoice.payment_status) == ("sent", "partially_paid")


def test_overpaid_invoice_stays_paid_when_a_payment_changes(app, admin_authenticated_client, user, test_client):
    invoice = _invoice(test_client, user, [("10", "100.00")])
    _pay(invoice, user, "1210.00")
    extra = _pay(invoice, user, "100.00")
    small = _pay(invoice, user, "50.00")
    assert _reload(invoice).payment_status == "overpaid"

    response = admin_authenticated_client.post(f"/payments/{small.id}/delete")
    assert response.status_code in (302, 303)
    invoice = _reload(invoice)
    assert (invoice.status, invoice.payment_status) == ("paid", "overpaid")

    assert PaymentService().delete_payment(extra.id, user.id)["success"]
    invoice = _reload(invoice)
    assert (invoice.status, invoice.payment_status) == ("paid", "fully_paid")


# --- credit notes -----------------------------------------------------------------------------------------


def test_credit_note_counts_once_issued_and_settles_the_invoice(app, user, test_client):
    invoice = _invoice(test_client, user, [("10", "100.00")])
    credit = CreditNoteService.create_amount_credit(invoice, user.id, Decimal("210.00"), reason="Goodwill")
    assert credit.status == "draft"
    assert _reload(invoice).outstanding_amount == Decimal("1210.00")

    CreditNoteService.issue_credit_note(credit)
    db.session.commit()
    invoice = _reload(invoice)
    assert invoice.outstanding_amount == Decimal("1000.00")
    assert (invoice.status, invoice.payment_status) == ("sent", "unpaid")

    _pay(invoice, user, "1000.00")
    invoice = _reload(invoice)
    assert invoice.outstanding_amount == Decimal("0.00")
    assert (invoice.status, invoice.payment_status) == ("paid", "fully_paid")


def test_credit_note_issued_after_the_payment_settles_the_invoice(app, user, test_client):
    invoice = _invoice(test_client, user, [("10", "100.00")])
    _pay(invoice, user, "1000.00")
    credit = CreditNoteService.create_amount_credit(invoice, user.id, Decimal("210.00"), reason="Goodwill")
    assert _reload(invoice).payment_status == "partially_paid"

    CreditNoteService.issue_credit_note(credit)
    db.session.commit()
    invoice = _reload(invoice)
    assert (invoice.status, invoice.payment_status) == ("paid", "fully_paid")


def test_full_credit_note_is_the_invoice_to_the_cent(app, user, test_client):
    invoice = _invoice(test_client, user, [("10", "100.00")], discount_percent=Decimal("10"))
    expense = Expense(user.id, "Train", "travel", Decimal("50.00"), date.today())
    expense.invoice_id = invoice.id
    db.session.add(expense)
    db.session.commit()
    invoice.calculate_totals()
    db.session.commit()
    assert invoice.total_amount == Decimal("1143.45")  # (1000 + 50) less 10%, plus 21%

    credit = CreditNoteService.create_full_credit(invoice, user.id, reason="Wrong client")
    assert credit.total_amount == credit.amount == Decimal("1143.45")
    assert sorted(item.description for item in credit.items) == ["Discount", "Train", "Work"]
    invoice = _reload(invoice)
    assert invoice.status == "cancelled"
    assert invoice.outstanding_amount == Decimal("0.00")

    with pytest.raises(ValueError):
        CreditNoteService.create_full_credit(invoice, user.id, reason="Again")
