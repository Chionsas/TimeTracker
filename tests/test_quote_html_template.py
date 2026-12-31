"""Quotes print from an HTML template, in the client's language and without internal notes."""

from datetime import date
from decimal import Decimal

import pytest

from app import db
from app.models import InvoiceHtmlTemplate, Quote, QuoteItem, Settings
from app.utils import invoice_pdf_html
from app.utils.invoice_pdf_html import build_context, render_invoice_html
from app.utils.invoice_templates import on_template_deleted, resolve_quote_template, used_by
from app.utils.pdf_generator import QuotePDFGenerator


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.fixture
def quote(app, test_client, admin_user):
    quote = Quote(
        quote_number="QUO/7",
        client_id=test_client.id,
        title="Website",
        created_by=admin_user.id,
        valid_until=date(2027, 1, 31),
        tax_rate=Decimal("21"),
        notes="Margin40percent",
        terms="Valid for a month",
        discount_type="percentage",
        discount_amount=Decimal("10"),
    )
    db.session.add(quote)
    db.session.flush()
    db.session.add(
        QuoteItem(
            quote_id=quote.id, description="Design", quantity=Decimal("2"), unit_price=Decimal("50"), unit="hours"
        )
    )
    db.session.flush()
    quote.calculate_totals()
    db.session.commit()
    return quote


@pytest.fixture
def template(app):
    template = InvoiceHtmlTemplate(name="Both", html="{{ document }}")
    db.session.add(template)
    db.session.commit()
    settings = Settings.get_settings()
    settings.quote_pdf_template = template.ref
    db.session.commit()
    return template


def test_the_context_adds_up(quote):
    context = build_context(quote, Settings.get_settings())

    assert context["document"] == "quote"
    assert (context["lines_total"], context["discount"], context["subtotal"]) == (100, 10, 90)
    assert context["total"] == Decimal("108.90")
    row = context["rows"][0]
    assert (row.description, row.quantity, row.unit, row.is_hours) == ("Design", 2, "hours", True)


def test_internal_notes_are_not_in_it(quote):
    context = build_context(quote, Settings.get_settings())

    assert not hasattr(context["quote"], "notes")
    assert "Margin40percent" not in str(context)
    assert context["terms"] == "Valid for a month"


@pytest.mark.parametrize("language", ["en", "lt"])
def test_it_speaks_the_clients_language(quote, language):
    quote.client.preferred_language = language
    db.session.commit()

    assert render_invoice_html("{{ lang }}", quote, strict=True) == language


def test_the_pdf_uses_the_chosen_template(quote, template, monkeypatch):
    monkeypatch.setattr(invoice_pdf_html, "html_to_pdf", lambda html, settings=None: html.encode())

    assert QuotePDFGenerator(quote, settings=Settings.get_settings()).generate_pdf() == b"quote"


def test_the_layout_designer_stays_the_default(quote):
    assert resolve_quote_template(Settings.get_settings()).is_visual


def test_a_deleted_template_gives_the_layout_designer_back(template):
    settings = Settings.get_settings()
    assert used_by()[template.ref]

    on_template_deleted(template, settings)

    assert settings.quote_pdf_template == "visual"


@pytest.mark.routes
def test_the_editor_previews_on_a_quote(admin_authenticated_client, quote):
    page = admin_authenticated_client.get("/admin/invoice-templates/builtin/simple").get_data(as_text=True)

    assert f'value="quote:{quote.id}"' in page


def test_a_seal_depends_on_the_text_and_the_servers_secret(app, quote, monkeypatch):
    def sealed(text):
        return render_invoice_html("{{ seal('" + text + "') }}", quote, strict=True)

    first = sealed("INV-1|100.00")

    assert len(first) == 64 and first == sealed("INV-1|100.00")
    assert first != sealed("INV-1|100.01")
    assert app.config["SECRET_KEY"] not in first
    monkeypatch.setitem(app.config, "SECRET_KEY", "another-secret")
    assert first != sealed("INV-1|100.00")
