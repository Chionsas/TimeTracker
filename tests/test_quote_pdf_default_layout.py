"""A quote without a designed layout prints as a quote: its number, dates, client and items."""

import io
import json
from datetime import date
from decimal import Decimal

import pytest

from app import db
from app.models import Quote, QuoteItem, QuotePDFTemplate
from app.utils.pdf_template_schema import get_default_template

SIZES = ["A4", "Letter", "Legal", "A3", "A5", "Tabloid"]


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.fixture
def quote(app, test_client, admin_user):
    test_client.address = "Laisvės al. 1, Kaunas"
    quote = Quote(
        quote_number="QUO-2026-0007",
        client_id=test_client.id,
        title="Website",
        created_by=admin_user.id,
        valid_until=date(2027, 1, 31),
        tax_rate=Decimal("21"),
    )
    quote.discount_type = "percentage"
    quote.discount_amount = Decimal("10")
    db.session.add(quote)
    db.session.flush()
    db.session.add(
        QuoteItem(quote_id=quote.id, description="Design work", quantity=Decimal("2"), unit_price=Decimal("50"))
    )
    db.session.flush()
    quote.calculate_totals()
    db.session.commit()
    return quote


def _texts(quote, page_size="A4"):
    """Each text element of the quote default, rendered as the PDF renders it."""
    from app.models import Settings
    from app.utils.pdf_generator import QuotePDFGenerator
    from app.utils.safe_template_render import render_sandboxed_string

    context = QuotePDFGenerator(quote, settings=Settings.get_settings(), page_size=page_size)
    context = context._prepare_quote_template_context()
    layout = get_default_template(page_size, "quote")
    return [
        render_sandboxed_string(e["text"], autoescape=False, **context)
        for e in layout["elements"]
        if e["type"] == "text"
    ]


def _pdf_text(response):
    pypdf = pytest.importorskip("pypdf")
    return "\n".join(page.extract_text() for page in pypdf.PdfReader(io.BytesIO(response.data)).pages)


@pytest.mark.parametrize("size", SIZES)
def test_the_quote_default_reads_quote_fields_only(size):
    layout = json.dumps(get_default_template(size, "quote"))

    assert "invoice." not in layout and "INVOICE" not in layout
    assert "QUOTE" in layout


def test_the_quote_default_shows_the_quote(quote):
    texts = _texts(quote)

    assert "QUOTE" in texts
    assert "QUO-2026-0007" in texts
    assert "31.01.2027" in texts
    assert quote.client.name in texts
    assert "Laisvės al. 1, Kaunas" in texts
    # amounts as the money format writes them, whatever its currency sign
    assert "Discount:" in texts and any(t.startswith("-") and "10.00" in t for t in texts)
    assert any("108.90" in t for t in texts)  # 100 - 10% + 21% tax
    assert not any(t in texts for t in ("Client Name", "Client Address", "N/A"))


def test_zero_tax_is_written_as_money(quote):
    quote.tax_rate = Decimal("0")
    quote.calculate_totals()
    db.session.commit()

    from app.models import Settings
    from app.utils.pdf_generator import QuotePDFGenerator

    generator = QuotePDFGenerator(quote, settings=Settings.get_settings())
    zero = generator._prepare_quote_template_context()["format_money"](0)
    texts = _texts(quote)

    assert zero != "0.00" and zero in texts
    assert "0.00" not in texts


def test_without_a_discount_the_row_stays_empty(quote):
    quote.discount_amount = None
    quote.calculate_totals()
    db.session.commit()

    assert "Discount:" not in _texts(quote)


@pytest.mark.routes
def test_export_without_a_designed_layout_prints_the_quote(admin_authenticated_client, quote):
    QuotePDFTemplate.query.delete()
    db.session.commit()

    response = admin_authenticated_client.get(f"/quotes/{quote.id}/export-pdf")

    assert response.status_code == 200
    text = _pdf_text(response)
    assert "QUOTE" in text and "INVOICE" not in text
    assert "QUO-2026-0007" in text and "Design work" in text


def _invoice_default_as_saved(renames):
    text = json.dumps(get_default_template("A4"))
    for new, old in renames:
        text = text.replace(new, old)
    return text


# Undoing the first n changes to the invoice default gives what an earlier version saved.
_RENAMES = QuotePDFTemplate._INVOICE_DEFAULT_RENAMES


@pytest.mark.routes
@pytest.mark.parametrize("undone", range(len(_RENAMES) + 1))
def test_a_saved_invoice_default_is_replaced_by_the_quote_default(admin_authenticated_client, quote, undone):
    template = QuotePDFTemplate.get_template("A4")
    template.template_json = _invoice_default_as_saved(_RENAMES[:undone])
    db.session.commit()

    response = admin_authenticated_client.get(f"/quotes/{quote.id}/export-pdf")

    assert response.status_code == 200
    db.session.expire_all()
    assert json.loads(db.session.get(QuotePDFTemplate, template.id).template_json) == get_default_template(
        "A4", "quote"
    )


@pytest.mark.routes
def test_a_designed_layout_is_kept(admin_authenticated_client, quote):
    designed = get_default_template("A4", "quote")
    designed["elements"][0]["text"] = "PASIŪLYMAS"
    template = QuotePDFTemplate.get_template("A4")
    template.template_json = json.dumps(designed)
    db.session.commit()

    admin_authenticated_client.get(f"/quotes/{quote.id}/export-pdf")

    db.session.expire_all()
    assert json.loads(db.session.get(QuotePDFTemplate, template.id).template_json) == designed


@pytest.mark.routes
def test_resetting_the_quote_layout_gives_the_quote_default(admin_authenticated_client):
    admin_authenticated_client.post("/admin/quote-pdf-layout/reset", data={"page_size": "A4"})

    template = QuotePDFTemplate.query.filter_by(page_size="A4").one()
    assert json.loads(template.template_json) == get_default_template("A4", "quote")
