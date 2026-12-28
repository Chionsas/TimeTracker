"""Late fees, the rows an invoice shows its client, and what hangs on a draft."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from app import db
from app.models import ClientNotification, ExtraGood, Invoice, InvoiceItem, Payment, Project, User
from app.models.payments import InvoiceReminderSchedule
from app.models.reminder_policy import ReminderPolicy, ReminderPolicyLevel
from app.services import invoice_reminder_service as reminders
from app.services.payment_service import PaymentService


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


def _invoice(user, client, number, status="sent", due=None, net="1000.00"):
    project = Project(name=f"Project {number}", client_id=client.id)
    db.session.add(project)
    db.session.flush()
    invoice = Invoice(
        invoice_number=number,
        project_id=project.id,
        client_name=client.name,
        client_id=client.id,
        due_date=due or date.today() + timedelta(days=14),
        created_by=user.id,
    )
    invoice.status = status
    db.session.add(invoice)
    db.session.flush()
    db.session.add(InvoiceItem(invoice.id, "Work", Decimal("1"), Decimal(net)))
    db.session.flush()
    invoice.calculate_totals()
    db.session.commit()
    return invoice


def _interest_policy(*offsets):
    policy = ReminderPolicy(name="Interest", active=True, is_default=True)
    db.session.add(policy)
    db.session.flush()
    for position, offset in enumerate(offsets):
        db.session.add(
            ReminderPolicyLevel(
                policy_id=policy.id,
                days_offset=offset,
                late_fee_type="percent_annual",
                late_fee_value=Decimal("36.5"),  # 0.1 % a day
                sort_order=position,
                active=True,
            )
        )
    db.session.commit()


def test_levels_that_fire_together_charge_each_day_once(app, user, test_client):
    today = date(2026, 3, 15)
    invoice = _invoice(user, test_client, "INV-1", due=today - timedelta(days=45))
    _interest_policy(7, 14, 30)

    reminders.process_due_reminders(today=today)

    db.session.refresh(invoice)
    assert invoice.late_fee_amount == Decimal("45.00")  # 45 days of 1.00, not three times that


def test_a_later_level_adds_the_days_since_the_one_before(app, user, test_client):
    today = date.today()
    invoice = _invoice(user, test_client, "INV-1", due=today - timedelta(days=30))
    _interest_policy(7, 30)
    # The first level went out on day 7 and charged those 7 days
    db.session.add(
        InvoiceReminderSchedule(
            invoice_id=invoice.id,
            days_offset=7,
            active=True,
            last_sent_at=datetime.combine(today - timedelta(days=23), datetime.min.time()),
        )
    )
    invoice.late_fee_amount = Decimal("7.00")
    db.session.commit()

    reminders.process_due_reminders(today=today)

    db.session.refresh(invoice)
    assert invoice.late_fee_amount == Decimal("30.00")


def test_interest_is_on_what_is_still_owed_and_not_before_the_due_date(app, user, test_client):
    today = date(2026, 3, 15)
    part_paid = _invoice(user, test_client, "INV-1", due=today - timedelta(days=10))
    part_paid.amount_paid = Decimal("600.00")
    not_due = _invoice(user, test_client, "INV-2", due=today + timedelta(days=3))
    _interest_policy(-5, 10)

    reminders.process_due_reminders(today=today)

    db.session.refresh(part_paid)
    db.session.refresh(not_due)
    assert part_paid.late_fee_amount == Decimal("4.00")  # 400 owed, 10 days
    assert not_due.late_fee_amount == Decimal("0.00")


def test_a_level_sent_before_the_due_date_takes_no_day_off_the_interest(app, user, test_client, time_freezer):
    due = date(2026, 3, 15)
    invoice = _invoice(user, test_client, "INV-1", due=due)
    _interest_policy(-5, 10)

    for day in (due - timedelta(days=3), due + timedelta(days=10)):
        time_freezer(f"{day} 09:00:00")
        reminders.process_due_reminders(today=day)

    db.session.refresh(invoice)
    assert invoice.late_fee_amount == Decimal("10.00")


def _with_goods_and_discount(user, client, **discount):
    invoice = _invoice(user, client, "INV-1")
    invoice.tax_rate = Decimal("21")
    db.session.add(
        ExtraGood(name="Licence", unit_price=Decimal("200"), quantity=1, created_by=user.id, invoice_id=invoice.id)
    )
    for field, value in discount.items():
        setattr(invoice, field, Decimal(value))
    db.session.flush()
    invoice.calculate_totals()
    db.session.commit()
    return invoice


@pytest.mark.parametrize(
    "discount, taken_off", [({"discount_amount": "100"}, "100.00"), ({"discount_percent": "10"}, "120.00")]
)
def test_builtin_pdf_totals_read_top_to_bottom(app, user, test_client, discount, taken_off):
    from app.utils.invoice_pdf_html import build_context

    context = build_context(_with_goods_and_discount(user, test_client, **discount))

    assert context["lines_total"] == Decimal("1200.00")
    assert context["discount"] == Decimal(taken_off)
    assert context["lines_total"] - context["discount"] == context["subtotal"]
    assert context["subtotal"] + context["tax_amount"] == context["total"]


def test_builtin_pdf_without_a_discount_has_no_discount_row(app, user, test_client):
    from app.utils.invoice_pdf_html import build_context

    context = build_context(_invoice(user, test_client, "INV-1"))
    assert context["discount"] == Decimal("0")
    assert context["subtotal"] == context["lines_total"] == Decimal("1000.00")


@pytest.mark.routes
def test_portal_invoice_lists_goods_and_names_the_discount(app, client, user, test_client):
    _with_goods_and_discount(user, test_client, discount_amount="100")
    User.query.filter_by(id=user.id).update(
        {"client_portal_enabled": True, "client_id": test_client.id}, synchronize_session=False
    )
    db.session.commit()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user.id)

    html = client.get("/client-portal/invoices/INV-1").get_data(as_text=True)

    assert "Licence" in html
    assert "Discount" in html
    assert "Tax" in html


def test_a_part_payment_is_not_announced_as_paid(app, user, test_client):
    invoice = _invoice(user, test_client, "INV-1")
    service = PaymentService()

    assert service.create_payment(invoice.id, Decimal("300"), date.today(), user.id)["success"]
    assert [n.title for n in ClientNotification.query.all()] == ["Payment Received: INV-1"]

    assert service.create_payment(invoice.id, Decimal("700"), date.today(), user.id)["success"]
    assert ClientNotification.query.order_by(ClientNotification.id.desc()).first().title == "Invoice Paid: INV-1"


def test_a_draft_with_a_payment_is_not_deleted_with_it(app, user, test_client):
    from app.services.invoice_service import InvoiceService

    invoice = _invoice(user, test_client, "DRAFT-900", status="draft")
    assert PaymentService().create_payment(invoice.id, Decimal("300"), date.today(), user.id)["success"]
    assert ClientNotification.query.count() == 0  # the client does not see a draft

    result = InvoiceService().delete_invoice(invoice.id, user.id)

    assert result["success"] is False
    assert result["error"] == "has_payments"
    assert Payment.query.filter_by(invoice_id=invoice.id).count() == 1
