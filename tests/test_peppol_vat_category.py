"""VAT categories and party identifiers in the Peppol BIS Billing 3.0 UBL.

The header's VAT breakdown and the lines must name the same category, a 0% rate is never
standard-rated (BR-S-05), and an exemption category carries its reason in the header only.
"""

import xml.etree.ElementTree as ET
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.integrations.peppol import (
    PeppolParty,
    _VatTreatment,
    build_peppol_ubl_credit_note_xml,
    build_peppol_ubl_invoice_xml,
)
from app.models.invoice import Invoice

CBC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"
CAC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}"

SELLER = PeppolParty("lt123456789012", "9937", "Seller", tax_id="LT123456789012", country_code="LT")
BUYER = PeppolParty("0000000097", "0208", "Buyer BV", tax_id="BE0000000097", country_code="BE")


def _item(rate=None, category=None, net="100.00"):
    item = SimpleNamespace(
        description="Consulting",
        quantity=Decimal("1"),
        unit_price=Decimal(net),
        line_net=Decimal(net),
        total_amount=Decimal(net),
        tax_rate=rate,
        vat_category=category,
    )
    item.effective_tax_rate = lambda inv: Decimal(str(inv.tax_rate if rate is None else rate))
    return item


def _invoice(rate="0", category=None, reason=None, code=None, items=None):
    items = items or [_item()]
    subtotal = sum(i.line_net for i in items)
    invoice = SimpleNamespace(
        id=1,
        invoice_number="INV-1",
        issue_date=date(2027, 1, 1),
        due_date=date(2027, 1, 31),
        notes=None,
        currency_code="EUR",
        buyer_reference="PO-1",
        project=None,
        subtotal=subtotal,
        tax_rate=Decimal(rate),
        amount_paid=Decimal("0"),
        discount_amount=0,
        discount_percent=0,
        vat_category=category,
        vat_exemption_reason=reason,
        vat_exemption_code=code,
        items=items,
        extra_goods=[],
        expenses=[],
    )
    invoice.tax_breakdown = lambda: Invoice.tax_breakdown(invoice)
    invoice.tax_amount = sum(Decimal(str(g["tax"])) for g in invoice.tax_breakdown())
    invoice.total_amount = subtotal + invoice.tax_amount
    return invoice


def _ubl(invoice, seller=SELLER, buyer=BUYER):
    return ET.fromstring(build_peppol_ubl_invoice_xml(invoice, seller, buyer)[0])


def _header(root):
    found = []
    for el in root.findall(f"{CAC}TaxTotal/{CAC}TaxSubtotal/{CAC}TaxCategory"):
        names = ("ID", "Percent", "TaxExemptionReasonCode", "TaxExemptionReason")
        found.append(tuple(el.findtext(CBC + name) for name in names))
    return found


def _lines(root, line="InvoiceLine"):
    found = root.findall(f"{CAC}{line}/{CAC}Item/{CAC}ClassifiedTaxCategory")
    assert not any(el.findall(CBC + "TaxExemptionReason") for el in found)
    return [(el.findtext(CBC + "ID"), el.findtext(CBC + "Percent")) for el in found]


@pytest.mark.parametrize(
    "category, header, line",
    [
        (None, ("E", "0.00", None, "VAT exempt"), ("E", "0.00")),
        ("S", ("E", "0.00", None, "VAT exempt"), ("E", "0.00")),
        ("E", ("E", "0.00", None, "VAT exempt"), ("E", "0.00")),
        ("Z", ("Z", "0.00", None, None), ("Z", "0.00")),
        ("AE", ("AE", "0.00", "VATEX-EU-AE", "Reverse charge"), ("AE", "0.00")),
        ("O", ("O", None, "VATEX-EU-O", "Not subject to VAT"), ("O", None)),
    ],
)
def test_zero_rate_names_one_category_in_header_and_lines(category, header, line):
    root = _ubl(_invoice(category=category))
    assert _header(root) == [header]
    assert _lines(root) == [line]


def test_standard_rate_is_unchanged():
    root = _ubl(_invoice(rate="21"))
    assert _header(root) == [("S", "21.00", None, None)]
    assert _lines(root) == [("S", "21.00")]


def test_mixed_invoice_gives_each_line_its_group():
    root = _ubl(_invoice(rate="21", items=[_item(), _item(rate=0, category="AE"), _item(rate=0, category="S")]))
    assert sorted(h[0] for h in _header(root)) == ["AE", "E", "S"]
    assert [line[0] for line in _lines(root)] == ["S", "AE", "E"]


def test_groups_that_end_in_one_category_share_a_subtotal():
    """BR-E-01: one breakdown per category and rate."""
    root = _ubl(_invoice(items=[_item(category="S"), _item(category="E")]))
    assert len(_header(root)) == 1
    assert root.findtext(f"{CAC}TaxTotal/{CAC}TaxSubtotal/{CBC}TaxableAmount") == "200.00"


def test_exemption_entered_on_the_invoice_is_used():
    root = _ubl(_invoice(category="E", reason="Small business", code="VATEX-EU-132"))
    assert _header(root) == [("E", "0.00", "VATEX-EU-132", "Small business")]


def test_code_of_another_category_is_dropped():
    """Peppol accepts VATEX-EU-O with category O only."""
    assert _VatTreatment(category="E", code="VATEX-EU-O").exemption("E") == ("VAT exempt", None)


def test_settings_defaults_apply_when_the_invoice_has_none():
    vat = _VatTreatment(default_category="AE", default_reason="Atvirkštinis apmokestinimas")
    assert vat.resolve(Decimal("0")) == "AE"
    assert vat.resolve(Decimal("21")) == "S"
    assert vat.exemption("AE") == ("Atvirkštinis apmokestinimas", "VATEX-EU-AE")
    # … but the default's reason is not given for another category
    assert vat.exemption("E") == ("VAT exempt", None)


def _legal_ids(root, kind="AccountingSupplierParty"):
    party = root.find(f"{CAC}{kind}/{CAC}Party")
    legal = party.find(f"{CAC}PartyLegalEntity/{CBC}CompanyID")
    return (
        None if legal is None else (legal.get("schemeID"), legal.text),
        party.findtext(f"{CAC}PartyTaxScheme/{CBC}CompanyID"),
    )


def test_endpoint_only_scheme_is_not_a_legal_id_scheme():
    """BR-CL-11: 99xx codes are for EndpointID; the VAT number stays in PartyTaxScheme."""
    root = _ubl(_invoice(category="AE"))
    endpoint = root.find(f"{CAC}AccountingSupplierParty/{CAC}Party/{CBC}EndpointID")
    assert (endpoint.get("schemeID"), endpoint.text) == ("9937", "lt123456789012")
    assert _legal_ids(root) == (None, "LT123456789012")
    assert _legal_ids(root, "AccountingCustomerParty") == (("0208", "0000000097"), "BE0000000097")


def test_seller_without_vat_id_is_still_identified():
    """BR-CO-26: without a VAT id the seller needs a legal id, here without a scheme."""
    seller = PeppolParty("lt123456789012", "9937", "Seller", country_code="LT")
    assert _legal_ids(_ubl(_invoice(), seller=seller)) == ((None, "lt123456789012"), None)


def test_not_subject_to_vat_names_no_vat_ids():
    """BR-O-02."""
    root = _ubl(_invoice(category="O"))
    assert _legal_ids(root) == ((None, "lt123456789012"), None)
    assert _legal_ids(root, "AccountingCustomerParty") == (("0208", "0000000097"), None)


@pytest.mark.parametrize("items", [[], [_item()]])
def test_credit_note_keeps_the_category_of_its_invoice(items):
    credit_note = SimpleNamespace(
        credit_number="CN-1",
        issue_date=date(2027, 1, 2),
        reason="Correction",
        subtotal=Decimal("100"),
        tax_rate=Decimal("0"),
        tax_amount=Decimal("0"),
        total_amount=Decimal("100"),
        items=items,
    )
    root = ET.fromstring(build_peppol_ubl_credit_note_xml(credit_note, _invoice(category="AE"), SELLER, BUYER)[0])
    assert _header(root) == [("AE", "0.00", "VATEX-EU-AE", "Reverse charge")]
    assert _lines(root, "CreditNoteLine") == [("AE", "0.00")]
