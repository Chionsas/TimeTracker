"""Tests for payment provider registry."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from app.payments.registry import PROVIDERS
from app.payments.stripe_provider import StripeProvider
from app.utils.stripe_integration import StripeIntegration


def test_provider_registry_includes_stripe_and_paypal():
    assert "stripe" in PROVIDERS
    assert "paypal" in PROVIDERS
    assert PROVIDERS["stripe"] is StripeProvider


def test_stripe_checkout_requires_api_key():
    provider = StripeProvider({"publishable_key": "pk_test"}, is_test_mode=True)
    result = provider.create_checkout_session(
        invoice_id=1,
        amount=100,
        currency="EUR",
        success_url="https://example.com/success",
        cancel_url="https://example.com/cancel",
    )
    assert result.success is False
    assert "API key" in (result.message or "")


def test_parse_gateway_config_plain_json(app):
    from app.models.payment_gateway import PaymentGateway
    from app.payments.registry import parse_gateway_config

    with app.app_context():
        gateway = PaymentGateway(
            name="test-stripe",
            provider="stripe",
            config='{"api_key": "sk_test"}',
            is_active=True,
        )
        parsed = parse_gateway_config(gateway)
        assert parsed.get("api_key") == "sk_test"


def _create_stripe_checkout(currency, amount):
    provider = StripeProvider({"api_key": "sk_test"}, is_test_mode=True)
    session = SimpleNamespace(id="cs_test_1", url="https://checkout.stripe.test/cs_test_1")
    with patch("stripe.checkout.Session.create", return_value=session) as create:
        result = provider.create_checkout_session(
            invoice_id=1,
            amount=Decimal(amount),
            currency=currency,
            success_url="https://example.com/success",
            cancel_url="https://example.com/cancel",
        )
    assert result.success is True
    return create.call_args.kwargs["line_items"][0]["price_data"]["unit_amount"]


def test_stripe_checkout_amount_in_cents_for_two_decimal_currency():
    assert _create_stripe_checkout("EUR", "19.99") == 1999


def test_stripe_checkout_amount_for_zero_decimal_currency():
    # Stripe takes JPY (and other zero-decimal currencies) in whole units.
    assert _create_stripe_checkout("JPY", "10000.00") == 10000


def test_stripe_checkout_rounds_fractional_zero_decimal_amount_half_up():
    # Invoice totals are stored with two decimals, so a JPY balance can be fractional.
    assert _create_stripe_checkout("JPY", "12345.67") == 12346
    assert _create_stripe_checkout("JPY", "12345.49") == 12345


def test_stripe_checkout_amount_for_three_decimal_currency():
    assert _create_stripe_checkout("KWD", "12.50") == 12500


def test_stripe_checkout_limits_payment_methods_to_card():
    # API 2026-09-30.endive removed `payment_method_types`; `allowed_payment_method_types` replaces it.
    provider = StripeProvider({"api_key": "sk_test"}, is_test_mode=True)
    session = SimpleNamespace(id="cs_test_1", url="https://checkout.stripe.test/cs_test_1")
    with patch("stripe.checkout.Session.create", return_value=session) as create:
        provider.create_checkout_session(
            invoice_id=1,
            amount=Decimal("19.99"),
            currency="EUR",
            success_url="https://example.com/success",
            cancel_url="https://example.com/cancel",
        )
    kwargs = create.call_args.kwargs
    assert kwargs["allowed_payment_method_types"] == ["card"]
    assert "payment_method_types" not in kwargs


def _stripe_webhook_amount(currency, amount_total):
    event = {
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "payment_intent": "pi_test_1",
                "metadata": {"invoice_id": "1"},
                "amount_total": amount_total,
                "currency": currency,
            }
        },
    }
    provider = StripeProvider({"api_key": "sk_test", "webhook_secret": "whsec_test"}, is_test_mode=True)
    with patch.object(StripeIntegration, "verify_webhook", return_value=event):
        result = provider.verify_webhook(b"{}", {"Stripe-Signature": "t=1,v1=x"})
    assert result.valid is True
    return result.amount


def test_stripe_webhook_amount_for_two_decimal_currency():
    assert _stripe_webhook_amount("eur", 1999) == Decimal("19.99")


def test_stripe_webhook_amount_for_zero_decimal_currency():
    assert _stripe_webhook_amount("jpy", 10000) == Decimal("10000")


def test_stripe_webhook_amount_for_three_decimal_currency():
    assert _stripe_webhook_amount("kwd", 12500) == Decimal("12.5")


def test_stripe_payment_intent_amount_for_zero_decimal_currency():
    intent = SimpleNamespace(client_secret="pi_test_1_secret")
    with patch("stripe.PaymentIntent.create", return_value=intent) as create:
        result = StripeIntegration("sk_test").create_payment_intent(
            amount=Decimal("10000.00"), currency="JPY", invoice_id=1
        )
    assert result["success"] is True
    assert create.call_args.kwargs["amount"] == 10000


def _settings_key(monkeypatch):
    import base64
    import os

    import app.utils.secret_crypto as secret_crypto

    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", base64.urlsafe_b64encode(os.urandom(32)).decode())
    monkeypatch.setattr(secret_crypto, "_FERNET", None)


def test_mollie_gateway_form_saves_its_api_key_and_test_mode(app, admin_authenticated_client, monkeypatch):
    from app.models import PaymentGateway
    from app.payments.registry import parse_gateway_config

    _settings_key(monkeypatch)
    # The whole form is submitted, Stripe's hidden (empty) fields first.
    response = admin_authenticated_client.post(
        "/payment-gateways/create",
        data={
            "name": "Mollie",
            "provider": "mollie",
            "api_key": "",
            "publishable_key": "",
            "mollie_api_key": "test_abc",
            "is_test_mode": "true",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        gateway = PaymentGateway.query.filter_by(name="Mollie").one()
        assert gateway.config.startswith("enc:v1:")
        assert parse_gateway_config(gateway) == {"api_key": "test_abc"}
        assert gateway.is_test_mode is True


def test_gateway_edit_updates_it_and_keeps_blank_secrets(app, admin_authenticated_client, monkeypatch):
    from app import db
    from app.models import PaymentGateway
    from app.payments.registry import parse_gateway_config

    _settings_key(monkeypatch)
    with app.app_context():
        gateway = PaymentGateway(name="Mollie", provider="mollie", config='{"api_key": ""}', is_active=True)
        db.session.add(gateway)
        db.session.commit()
        gateway_id = gateway.id

    page = admin_authenticated_client.get(f"/payment-gateways/create?edit={gateway_id}")
    assert page.status_code == 200
    assert b'value="Mollie"' in page.data

    url = f"/payment-gateways/create?edit={gateway_id}"
    assert admin_authenticated_client.post(url, data={"name": "Mollie", "provider": "mollie", "mollie_api_key": "live_x"}).status_code == 302
    # Saved again with the key left blank and test mode on: the key stays.
    assert admin_authenticated_client.post(url, data={"name": "Mollie", "provider": "mollie", "mollie_api_key": "", "is_test_mode": "true"}).status_code == 302
    with app.app_context():
        assert PaymentGateway.query.count() == 1
        gateway = db.session.get(PaymentGateway, gateway_id)
        assert parse_gateway_config(gateway) == {"api_key": "live_x"}
        assert gateway.is_test_mode is True


def test_nano_gateway_edit_keeps_blank_fields(app, admin_authenticated_client, monkeypatch):
    from app import db
    from app.models import PaymentGateway
    from app.payments.registry import parse_gateway_config

    _settings_key(monkeypatch)
    account = "nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3"
    form = {"name": "Nano", "provider": "nano"}
    created = admin_authenticated_client.post(
        "/payment-gateways/create", data={**form, "nano_address": account, "nano_quote_minutes": "45"}
    )
    assert created.status_code == 302
    with app.app_context():
        gateway_id = PaymentGateway.query.one().id

    url = f"/payment-gateways/create?edit={gateway_id}"
    assert admin_authenticated_client.post(url, data={**form, "is_test_mode": "true"}).status_code == 302
    # A mistyped address is refused, and the form still edits this gateway.
    refused = admin_authenticated_client.post(url, data={**form, "nano_address": "nano_typo"})
    assert refused.status_code == 200
    assert b'value="Nano"' in refused.data
    with app.app_context():
        gateway = PaymentGateway.query.one()
        config = parse_gateway_config(gateway)
        assert config["address"] == account
        assert config["quote_minutes"] == "45"
        assert gateway.is_test_mode is True
