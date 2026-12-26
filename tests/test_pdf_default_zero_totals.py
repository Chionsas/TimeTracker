"""The invoice default layout writes a zero total in the money format, not as a bare "0.00"."""

from decimal import Decimal

import pytest

from app import db
from app.utils.pdf_template_schema import get_default_template


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


def _texts(invoice):
    """Each text element of the invoice default as the PDF renders it, and zero in its money format."""
    from app.models import Settings
    from app.utils.pdf_generator import InvoicePDFGenerator
    from app.utils.safe_template_render import render_sandboxed_string

    context = InvoicePDFGenerator(invoice, settings=Settings.get_settings())._prepare_template_context()
    texts = [
        render_sandboxed_string(e["text"], autoescape=False, **context)
        for e in get_default_template("A4")["elements"]
        if e["type"] == "text"
    ]
    return texts, context["format_money"](0)


def test_zero_tax_is_written_as_money(invoice_with_items):
    invoice, _ = invoice_with_items
    invoice.tax_rate = Decimal("0")
    invoice.calculate_totals()
    db.session.commit()

    texts, zero = _texts(invoice)

    assert zero != "0.00"
    assert "0.00" not in texts
    assert texts.count(zero) == 1  # tax; subtotal and total are 1050.00


def test_an_empty_invoice_writes_every_total_as_money(invoice):
    texts, zero = _texts(invoice)

    assert "0.00" not in texts
    assert texts.count(zero) == 3
