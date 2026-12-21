"""Mollie reports a payment back through the webhook it is told about."""

from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app import db
from app.models import Invoice, InvoiceItem, PaymentGateway, Project


class TestWebhooksTakeCallsWithoutCsrf:
    @pytest.fixture
    def app_config(self, app_config):
        config = dict(app_config)
        config["WTF_CSRF_ENABLED"] = True  # as in production
        return config

    @pytest.mark.parametrize("provider", ["stripe", "paypal", "mollie"])
    def test_provider_call_reaches_the_handler(self, app, provider):
        # No gateway is set up, so the handler itself answers "not found"; CSRF would answer 400 first.
        response = app.test_client().post(f"/payment-gateways/{provider}/webhook", data="id=tr_x")
        assert response.status_code == 404
        assert response.get_json() == {"error": "Gateway not found"}


def _checkout(base_url):
    from app.payments.mollie_provider import MollieProvider

    reply = MagicMock(status_code=201)
    reply.json.return_value = {"id": "tr_1", "_links": {"checkout": {"href": "https://mollie.test/pay"}}}
    with patch("app.payments.mollie_provider.requests.post", return_value=reply) as post:
        MollieProvider({"api_key": "test_x"}).create_checkout_session(
            invoice_id=1,
            amount=Decimal("10"),
            currency="EUR",
            success_url=f"{base_url}/ok",
            cancel_url=f"{base_url}/no",
        )
    return post.call_args.kwargs["json"]


def test_mollie_payment_names_the_public_webhook(app):
    app.config["SERVER_NAME"] = None  # as in production: the host the request came in on
    with app.test_request_context(base_url="https://c6s.dev"):
        assert _checkout("https://c6s.dev")["webhookUrl"] == "https://c6s.dev/payment-gateways/mollie/webhook"
    with app.test_request_context(base_url="http://localhost:5000"):
        assert "webhookUrl" not in _checkout("http://localhost:5000")


def _unpaid_invoice(user, test_client):
    project = Project(name="Project", client_id=test_client.id)
    db.session.add(project)
    db.session.flush()
    invoice = Invoice(
        invoice_number="2MM-007",
        project_id=project.id,
        client_name=test_client.name,
        client_id=test_client.id,
        due_date=date.today() + timedelta(days=14),
        created_by=user.id,
    )
    invoice.status = "sent"
    db.session.add(invoice)
    db.session.flush()
    db.session.add(InvoiceItem(invoice.id, "Work", Decimal("1"), Decimal("50.00")))
    db.session.flush()
    invoice.calculate_totals()
    db.session.add(PaymentGateway(name="Mollie", provider="mollie", config='{"api_key": "test_x"}', is_active=True))
    db.session.commit()
    return invoice


def test_mollie_webhook_form_post_marks_the_invoice_paid(app, client, user, test_client, monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)
    invoice = _unpaid_invoice(user, test_client)
    paid = MagicMock(status_code=200)
    paid.json.return_value = {
        "id": "tr_paid",
        "status": "paid",
        "amount": {"value": str(invoice.total_amount), "currency": "EUR"},
        "metadata": {"invoice_id": str(invoice.id)},
    }
    # As Mollie sends it: an ordinary form post, id=tr_…
    with patch("app.payments.mollie_provider.requests.get", return_value=paid) as get:
        response = client.post("/payment-gateways/mollie/webhook", data={"id": "tr_paid"})
    assert response.status_code == 200
    assert get.call_args.args[0] == "https://api.mollie.com/v2/payments/tr_paid"
    db.session.refresh(invoice)
    assert invoice.payment_status == "fully_paid"

    # Mollie calls again (a retry): still one payment.
    with patch("app.payments.mollie_provider.requests.get", return_value=paid):
        client.post("/payment-gateways/mollie/webhook", data={"id": "tr_paid"})
    from app.models import Payment

    assert Payment.query.filter_by(gateway_transaction_id="tr_paid").count() == 1


@pytest.mark.parametrize("payment_id", ["", "../customers", "tr_x/refunds", "tr_x?testmode=true", "ord_x"])
def test_mollie_webhook_takes_only_a_payment_id(app, client, user, test_client, payment_id):
    _unpaid_invoice(user, test_client)
    with patch("app.payments.mollie_provider.requests.get") as get:
        response = client.post("/payment-gateways/mollie/webhook", data={"id": payment_id})
    assert response.status_code == 400
    get.assert_not_called()


def test_a_payment_that_cannot_be_recorded_is_not_acknowledged(app, client, user, test_client, monkeypatch):
    """The invoice was cancelled while its checkout was open: Mollie has the money, the ledger refuses it."""
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)
    invoice = _unpaid_invoice(user, test_client)
    invoice.status = "cancelled"
    db.session.commit()
    paid = MagicMock(status_code=200)
    paid.json.return_value = {
        "id": "tr_late",
        "status": "paid",
        "amount": {"value": str(invoice.total_amount), "currency": "EUR"},
        "metadata": {"invoice_id": str(invoice.id)},
    }
    with patch("app.payments.mollie_provider.requests.get", return_value=paid):
        response = client.post("/payment-gateways/mollie/webhook", data={"id": "tr_late"})
    assert response.status_code == 500
    from app.models import Payment

    assert Payment.query.filter_by(invoice_id=invoice.id).count() == 0


def test_no_checkout_for_a_cancelled_invoice(app, user, test_client):
    from app.services.checkout_service import CheckoutService

    invoice = _unpaid_invoice(user, test_client)
    invoice.status = "cancelled"
    db.session.commit()
    with app.test_request_context("/", base_url="https://c6s.dev"), patch(
        "app.payments.mollie_provider.requests.post"
    ) as post:
        result = CheckoutService().start_checkout(
            invoice, success_endpoint="client_portal.dashboard", cancel_endpoint="client_portal.dashboard",
            success_values={}, cancel_values={},
        )
    assert result["success"] is False
    post.assert_not_called()
