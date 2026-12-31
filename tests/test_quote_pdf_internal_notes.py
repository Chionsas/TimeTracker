"""A quote's internal notes ("not visible to client") stay out of its PDF."""

import io
import json

import pytest

from app import db
from app.models import Quote, QuotePDFTemplate, Settings
from app.utils.pdf_generator import QuotePDFGenerator

SECRET = "Margin40percent"


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.fixture
def quote(app, test_client, admin_user):
    quote = Quote(
        quote_number="QUO-2026-0042",
        client_id=test_client.id,
        title="Website",
        created_by=admin_user.id,
        notes=SECRET,
        terms="Validforamonth",
    )
    db.session.add(quote)
    db.session.commit()
    return quote


def _pdf_text(data):
    pypdf = pytest.importorskip("pypdf")
    return "\n".join(page.extract_text() for page in pypdf.PdfReader(io.BytesIO(data)).pages)


def _text(y, text):
    return {"type": "text", "x": 40, "y": y, "width": 400, "text": text, "style": {"font": "Helvetica", "size": 10}}


@pytest.mark.routes
def test_the_default_layout_leaves_them_out(admin_authenticated_client, quote):
    QuotePDFTemplate.query.delete()
    db.session.commit()

    response = admin_authenticated_client.get(f"/quotes/{quote.id}/export-pdf")

    assert response.status_code == 200
    assert response.data.startswith(b"%PDF")
    assert SECRET not in _pdf_text(response.data)


def test_a_saved_layout_that_prints_them_leaves_them_blank(quote):
    template = QuotePDFTemplate.get_template("A4")
    template.template_json = json.dumps(
        {
            "page": {"size": "A4"},
            "elements": [
                _text(40, "{{ quote.quote_number }}"),
                _text(80, "[{{ quote.notes }}]"),
                _text(120, "[{{ invoice.notes }}]"),
                _text(160, "{{ quote.terms }}"),
            ],
        }
    )
    db.session.commit()

    text = _pdf_text(QuotePDFGenerator(quote, settings=Settings.get_settings()).generate_pdf())

    assert SECRET not in text
    assert text.count("[]") == 2
    assert "QUO-2026-0042" in text and "Validforamonth" in text


@pytest.mark.routes
def test_the_designer_does_not_offer_them(admin_authenticated_client):
    page = admin_authenticated_client.get("/admin/quote-pdf-layout").get_data(as_text=True)

    assert 'data-type="terms"' in page
    assert 'data-type="notes"' not in page
    assert "quote.notes" not in page and "invoice.notes" not in page
