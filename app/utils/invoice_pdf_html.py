"""Invoice or quote PDF from an HTML template.

A template is one HTML page with its own ``<style>``, laid out in normal document flow.
It is rendered with Jinja in a sandbox and turned into a PDF by WeasyPrint, so long
tables break across pages on their own and repeat their header. The same HTML is the
browser preview, so the preview is what ends up in the PDF.

Which template an invoice uses is decided in ``app/utils/invoice_templates.py``.

Safety: templates are written by admins and may be uploaded as files, so

- Jinja runs in ``SandboxedEnvironment`` (no ``__class__`` tricks, no Flask globals);
- WeasyPrint gets a URL fetcher that serves only the bundled fonts (``fonts/<file>``),
  the seller's logo (``logo``) and small ``data:`` URIs. No server files, no network.
"""

from __future__ import annotations

import difflib
import hashlib
import hmac
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from flask import current_app
from jinja2 import StrictUndefined, TemplateSyntaxError, Undefined, UndefinedError
from jinja2.sandbox import SandboxedEnvironment, SecurityError
from markupsafe import Markup, escape

DEFAULT_DATE_FORMAT = "%d/%m/%Y"
MAX_TEMPLATE_BYTES = 512 * 1024
MAX_DATA_URI_BYTES = 1024 * 1024

FONTS_DIR = Path(__file__).resolve().parent.parent / "resources" / "fonts"
ASSET_BASE = "https://tt-assets.invalid/"  # never fetched from the network: see AssetFetcher

# Variables a template can use. Shown on the edit page; used for "did you mean" hints.
TEMPLATE_VARIABLES = [
    ("document", "'invoice' or 'quote': one template can print both"),
    ("lang", "Language code of the document, e.g. 'en': the client's language, else the current one"),
    ("quote.quote_number", "Quotes only: quote number (inside {% if document == 'quote' %})"),
    ("quote.valid_until", "Quotes only: last day of the offer (use doc_date)"),
    ("quote.payment_terms", "Quotes only: payment terms"),
    ("invoice.display_number", "Invoice number as the client sees it (the printed number, else the number)"),
    ("invoice.invoice_number", "Invoice number"),
    ("invoice.issue_date", "Issue date (use doc_date)"),
    ("invoice.due_date", "Due date (use doc_date)"),
    ("invoice.status", "Status"),
    (
        "portal_path",
        "Path of the document's page in the client portal, e.g. /client-portal/invoices/7; "
        "empty if the client can't open it there",
    ),
    ("seller.name", "Our company or legal entity"),
    ("seller.tax_id", "Our tax ID (VAT number, else registration number)"),
    ("seller.vat_number", "Our VAT number"),
    ("seller.registration_number", "Our registration number"),
    ("seller.address", "Our address"),
    ("seller.country", "Our country code"),
    ("seller.email", "Our e-mail"),
    ("seller.phone", "Our phone"),
    ("seller.website", "Our website"),
    ("seller.logo", "Logo address for <img src>, empty if none"),
    ("payment_details", "Where to pay: bank details as printed"),
    ("buyer.name", "Client name (Bill to legal entity, else client)"),
    ("buyer.tax_id", "Client tax number (VAT number, else registration number)"),
    ("buyer.vat_number", "Client VAT number"),
    ("buyer.registration_number", "Client registration number"),
    ("buyer.country", "Client country code"),
    ("buyer.address", "Client address"),
    ("buyer.email", "Client e-mail"),
    ("buyer.phone", "Client phone"),
    ("buyer.bank_info", "Client bank details (client custom field bank_details)"),
    (
        "rows",
        "Invoice lines: row.number, row.description, row.quantity, row.unit_price, row.total, row.kind "
        "(time, manual_hours, manual, cost, goods, expense; item on a quote), row.is_hours (the line bills "
        "hours), row.unit (quotes: the line's unit, e.g. hours)",
    ),
    ("show_hours", "True if any line bills hours (row.is_hours)"),
    ("currency", "Invoice currency"),
    ("subtotal", "Subtotal, after the invoice discount"),
    ("lines_total", "Sum of the lines, before the invoice discount"),
    ("tax_rate", "VAT rate, %"),
    ("tax_amount", "VAT amount"),
    ("discount", "Invoice discount amount (lines_total less subtotal)"),
    ("show_breakdown", "True if there is VAT or a discount"),
    ("total", "Total to pay"),
    ("payment_purpose", "Invoice notes"),
    ("terms", "Invoice terms, else default terms from Settings"),
    ("money(x)", "16666.66 -> 16 666.66"),
    ("qty(x)", "24.50 -> 24.5"),
    ("doc_date(d)", "Date as 30/10/2026; doc_date(d, '%d.%m.%Y') for another format"),
    ("lines(text)", "Text with its line breaks kept"),
    ("paragraphs(text)", "Blank line = new paragraph"),
    (
        "seal(text)",
        "64 hex digits that only this server can work out for the text (HMAC with its secret key), "
        "e.g. to draw or print something a changed copy can't match",
    ),
]


# ---------------------------------------------------------------------------
# Formatting helpers (template functions)
# ---------------------------------------------------------------------------


def _to_decimal(value: Any) -> Decimal:
    if value is None or value == "" or isinstance(value, Undefined):
        return Decimal("0")
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal("0")


def format_amount(value: Any, thousands: str = " ", decimals: int = 2) -> str:
    """16666.66 -> '16 666.66' (non-breaking space between thousands)."""
    number = _to_decimal(value).quantize(Decimal(1).scaleb(-decimals))
    return f"{number:,.{decimals}f}".replace(",", thousands)


def format_quantity(value: Any) -> str:
    """Hours without trailing zeros: 96 -> '96', 24.50 -> '24.5'."""
    return f"{_to_decimal(value).normalize():f}"


def format_doc_date(value: Any, fmt: Optional[str] = None) -> str:
    if not value or isinstance(value, Undefined):
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        value = value.date()
    if not isinstance(value, date):
        return str(value)
    return value.strftime(fmt or DEFAULT_DATE_FORMAT)


def text_lines(value: Any) -> Markup:
    """Escape text and keep its line breaks."""
    if not value or isinstance(value, Undefined):
        return Markup("")
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    return Markup("<br>").join(escape(line) for line in text.split("\n"))


def text_paragraphs(value: Any) -> Markup:
    """Blank line = new paragraph, single line break = <br>."""
    if not value or isinstance(value, Undefined):
        return Markup("")
    text = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    blocks = [b for b in re.split(r"\n\s*\n", text) if b.strip()]
    return Markup("").join(Markup("<p>") + text_lines(b) + Markup("</p>") for b in blocks)


def seal(text: Any) -> str:
    """HMAC-SHA256 of ``text`` under the app's SECRET_KEY, as hex. A new SECRET_KEY changes every seal."""
    key = hmac.new(str(current_app.config["SECRET_KEY"]).encode(), b"document-seal", hashlib.sha256).digest()
    return hmac.new(key, str(text).encode(), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------


def _as_list(rel: Any) -> list:
    if rel is None:
        return []
    if hasattr(rel, "all"):
        try:
            return list(rel.all())
        except Exception:
            return []
    try:
        return list(rel)
    except TypeError:
        return []


def _line_items(invoice) -> List[SimpleNamespace]:
    """Items, extra goods and billed expenses as one list of rows.

    Each row says what it is: ``kind`` (an invoice line's own kind: ``time``, ``manual_hours``,
    ``manual``, ``cost``; ``goods``; ``expense``) and ``is_hours`` (it bills hours), so a template
    need not guess the unit from the quantity: a time line of exactly 1 hour is still hours.
    """
    from app.services.invoice_time_service import HOURS_LINE_KINDS

    rows: List[SimpleNamespace] = []

    items = _as_list(getattr(invoice, "items", None))
    items.sort(key=lambda i: (getattr(i, "position", 0) or 0, getattr(i, "id", 0) or 0))
    for item in items:
        kind = getattr(item, "kind", None) or "manual"
        rows.append(
            SimpleNamespace(
                description=getattr(item, "description", "") or "",
                quantity=_to_decimal(getattr(item, "quantity", 1)),
                unit_price=_to_decimal(getattr(item, "unit_price", 0)),
                total=_to_decimal(getattr(item, "total_amount", 0)),
                kind=kind,
                is_hours=kind in HOURS_LINE_KINDS,
            )
        )

    for good in _as_list(getattr(invoice, "extra_goods", None)):
        parts = [getattr(good, "name", "") or ""]
        if getattr(good, "description", None):
            parts.append(str(good.description))
        rows.append(
            SimpleNamespace(
                description="\n".join(p for p in parts if p),
                quantity=_to_decimal(getattr(good, "quantity", 1)),
                unit_price=_to_decimal(getattr(good, "unit_price", 0)),
                total=_to_decimal(getattr(good, "total_amount", 0)),
                kind="goods",
                is_hours=False,
            )
        )

    for expense in _as_list(getattr(invoice, "expenses", None)):
        parts = [getattr(expense, "title", "") or ""]
        if getattr(expense, "description", None):
            parts.append(str(expense.description))
        amount = _to_decimal(getattr(expense, "total_amount", None) or getattr(expense, "amount", 0))
        rows.append(
            SimpleNamespace(
                description="\n".join(p for p in parts if p),
                quantity=Decimal("1"),
                unit_price=amount,
                total=amount,
                kind="expense",
                is_hours=False,
            )
        )

    for index, row in enumerate(rows, start=1):
        row.number = index
        row.unit = ""
    return rows


def _quote_rows(quote) -> List[SimpleNamespace]:
    from app.utils.pdf_generator_fallback import format_quote_item_description_for_pdf

    rows = []
    for index, item in enumerate(_as_list(getattr(quote, "items", None)), start=1):
        unit = (getattr(item, "unit", None) or "").strip()
        rows.append(
            SimpleNamespace(
                number=index,
                description=format_quote_item_description_for_pdf(item),
                quantity=_to_decimal(item.quantity),
                unit_price=_to_decimal(item.unit_price),
                total=_to_decimal(item.total_amount),
                kind=getattr(item, "line_kind", None) or "item",
                is_hours=unit.lower() in ("h", "hour", "hours"),
                unit=unit,
            )
        )
    return rows


def _logo_path(settings) -> Optional[Path]:
    try:
        if settings is not None and settings.has_logo():
            path = settings.get_logo_path()
            if path and Path(path).is_file():
                return Path(path)
    except Exception:
        pass
    return None


def _seller(settings) -> SimpleNamespace:
    """Who issues the invoice, read from ``settings`` (the invoice's own seller when the
    PDF generator passes legal-entity settings, else the company from Settings)."""

    def get(attr: str) -> str:
        return str(getattr(settings, attr, "") or "").strip() if settings is not None else ""

    vat = get("company_vat_number") or get("company_tax_id")
    return SimpleNamespace(
        name=get("company_name"),
        tax_id=get("company_tax_id"),
        vat_number=vat,
        registration_number=get("company_registration_number") or get("company_tax_id"),
        address=get("company_address"),
        country=get("company_country"),
        email=get("company_email"),
        phone=get("company_phone"),
        website=get("company_website"),
        logo="logo" if _logo_path(settings) else "",
    )


def buyer_details(invoice) -> SimpleNamespace:
    """Who is billed: the invoice's Bill to legal entity (its snapshot) when there is one, else the client."""
    client = getattr(invoice, "client", None)
    custom = getattr(client, "custom_fields", None) or {}
    if not isinstance(custom, dict):
        custom = {}
    snap = getattr(invoice, "buyer_snapshot", None) or {}
    if not isinstance(snap, dict):
        snap = {}

    def pick(*values) -> str:
        for value in values:
            if value:
                return str(value).strip()
        return ""

    vat = pick(snap.get("vat_number"), getattr(client, "vat_id", None))
    registration = pick(snap.get("registration_number"))
    return SimpleNamespace(
        name=pick(snap.get("legal_name"), getattr(invoice, "client_name", None), getattr(client, "name", None)),
        tax_id=vat or registration,
        vat_number=vat,
        registration_number=registration,
        country=pick(snap.get("country"), getattr(client, "country", None)),
        address=pick(snap.get("address"), getattr(invoice, "client_address", None), getattr(client, "address", None)),
        email=pick(snap.get("email"), getattr(invoice, "client_email", None), getattr(client, "email", None)),
        phone=pick(getattr(client, "phone", None)),
        bank_info=pick(custom.get("bank_details")),
    )


def is_quote(document) -> bool:
    return hasattr(document, "quote_number")


def _helpers(document, sending) -> Dict[str, Any]:
    from flask_babel import get_locale

    from app.utils.portal_links import portal_path

    locale = get_locale()
    return {
        "lang": locale.language if locale else "en",
        "portal_path": portal_path(document, sending),
        "money": format_amount,
        "qty": format_quantity,
        "doc_date": format_doc_date,
        "lines": text_lines,
        "paragraphs": text_paragraphs,
        "seal": seal,
    }


def build_quote_context(quote, settings=None, sending=False) -> Dict[str, Any]:
    """A quote under the names invoices use, so a template can print both."""
    if settings is None:
        from app.models import Settings

        settings = Settings.get_settings()

    rows = _quote_rows(quote)
    lines_total = _to_decimal(quote.subtotal)
    discount = _to_decimal(quote.discount_value)
    tax_amount = _to_decimal(quote.tax_amount)
    # Only what the client may see: a quote's notes are internal
    shown = ("quote_number", "url_number", "title", "description", "status", "created_at", "valid_until")
    return {
        "document": "quote",
        "quote": SimpleNamespace(
            payment_terms=quote.payment_terms or "", **{name: getattr(quote, name, None) for name in shown}
        ),
        "seller": _seller(settings),
        "buyer": buyer_details(quote),
        "payment_details": (getattr(settings, "company_bank_info", "") or "").strip(),
        "rows": rows,
        "show_hours": any(r.is_hours for r in rows),
        "currency": quote.currency_code or getattr(settings, "currency", None) or "EUR",
        "subtotal": lines_total - discount,
        "lines_total": lines_total,
        "tax_rate": _to_decimal(quote.tax_rate),
        "tax_amount": tax_amount,
        "discount": discount,
        "show_breakdown": bool(tax_amount or discount),
        "total": _to_decimal(quote.total_amount),
        "payment_purpose": "",
        "terms": quote.terms or "",
        **_helpers(quote, sending),
    }


def build_context(invoice, settings=None, sending=False) -> Dict[str, Any]:
    if is_quote(invoice):
        return build_quote_context(invoice, settings, sending)
    if settings is None:
        from app.models import Settings

        settings = Settings.get_settings()

    rows = _line_items(invoice)
    subtotal = _to_decimal(getattr(invoice, "subtotal", None))
    tax_amount = _to_decimal(getattr(invoice, "tax_amount", None))
    lines_total = sum((r.total for r in rows), Decimal("0"))
    # What the invoice discount took off, whether set as an amount or a percent: the subtotal is after it
    discount = Decimal("0")
    if _to_decimal(getattr(invoice, "discount_amount", None)) or _to_decimal(
        getattr(invoice, "discount_percent", None)
    ):
        discount = max(lines_total - subtotal, Decimal("0"))
    total = _to_decimal(getattr(invoice, "total_amount", None))
    if not total and rows:
        total = sum((r.total for r in rows), Decimal("0"))

    terms = getattr(invoice, "terms", None) or getattr(settings, "invoice_terms", None) or ""
    payment_details = (
        getattr(invoice, "payment_details_text", None)
        or getattr(settings, "payment_text", None)  # legal-entity seller: the raw Pay to text
        or getattr(settings, "company_bank_info", "")
    )

    from app.utils.invoice_numbering import InvoicePdfView

    return {
        "document": "invoice",
        "invoice": InvoicePdfView(invoice, settings),
        "seller": _seller(settings),
        "buyer": buyer_details(invoice),
        "payment_details": (payment_details or "").strip(),
        "rows": rows,
        "show_hours": any(r.is_hours for r in rows),
        "currency": (getattr(invoice, "currency_code", None) or getattr(settings, "currency", None) or "EUR"),
        "subtotal": subtotal,
        "lines_total": lines_total,
        "tax_rate": _to_decimal(getattr(invoice, "tax_rate", None)),
        "tax_amount": tax_amount,
        "discount": discount,
        "show_breakdown": bool(tax_amount or discount),
        "total": total,
        "payment_purpose": getattr(invoice, "notes", None) or "",
        "terms": terms,
        **_helpers(invoice, sending),
    }


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


class TemplateError(Exception):
    """A template that cannot be rendered. ``line`` is 1-based when known."""

    def __init__(self, message: str, line: Optional[int] = None, hint: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.hint = hint

    def as_dict(self):
        return {"error": self.message, "line": self.line, "hint": self.hint}


def _environment(strict: bool) -> SandboxedEnvironment:
    # codeql[py/template-injection]: admin-authored invoice templates, sandboxed
    return SandboxedEnvironment(autoescape=True, undefined=StrictUndefined if strict else Undefined)


def _error_line(source: str, exc: Exception) -> Optional[int]:
    """Best effort: the template line an exception points to."""
    line = getattr(exc, "lineno", None)
    if line:
        return line
    tb = exc.__traceback__
    found = None
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == "<template>":
            found = tb.tb_lineno
        tb = tb.tb_next
    return found


def _undefined_name(message: str, source: str, line: Optional[int]) -> Optional[str]:
    """The name a template used that does not exist, e.g. ``buyer.vat``."""
    m = re.search(r"'([^']+)' is undefined", message)
    if m:
        return m.group(1)
    m = re.search(r"has no attribute '([^']+)'", message)
    if not m:
        return None
    attr = m.group(1)
    if line:
        lines = source.splitlines()
        if 0 < line <= len(lines):
            full = re.search(r"([A-Za-z_][\w]*(?:\.[A-Za-z_]\w*)*\." + re.escape(attr) + r")\b", lines[line - 1])
            if full:
                return full.group(1)
    return attr


_ALIASES = {
    "vat": "tax_id",
    "vat_id": "tax_id",
    "tax": "tax_id",
    "tax_number": "tax_id",
    "iban": "payment_details",
    "bank": "payment_details",
    "bank_details": "payment_details",
    "number": "display_number",
    "date": "issue_date",
    "items": "rows",
    "lines": "rows",
    "amount": "total",
}


def _closest_variable(name: str) -> Optional[str]:
    names = [v.split("(")[0] for v, _ in TEMPLATE_VARIABLES]
    head, _, tail = name.rpartition(".")
    alias = _ALIASES.get(tail)
    if alias:
        for candidate in (f"{head}.{alias}" if head else alias, alias):
            if candidate in names:
                return candidate
    match = difflib.get_close_matches(name, names, n=1, cutoff=0.6)
    if match:
        return match[0]
    tail = name.rsplit(".", 1)[-1]
    head = name.rsplit(".", 1)[0] if "." in name else ""
    same_head = [n for n in names if head and n.startswith(head + ".")]
    match = difflib.get_close_matches(f"{head}.{tail}" if head else tail, same_head or names, n=1, cutoff=0.4)
    return match[0] if match else None


def render_html_source(source: str, context: Dict[str, Any], strict: bool = False) -> str:
    """Render template ``source`` in the sandbox. Raises ``TemplateError``."""
    if source is None:
        source = ""
    try:
        template = _environment(strict).from_string(source)
    except TemplateSyntaxError as exc:
        raise TemplateError(f"Template syntax error: {exc.message}", line=exc.lineno) from exc
    try:
        return template.render(**context)
    except UndefinedError as exc:
        line = _error_line(source, exc)
        name = _undefined_name(str(exc), source, line)
        hint = _closest_variable(name) if name else None
        message = f"{name} is not a template variable" if name else str(exc)
        raise TemplateError(message, line=line, hint=hint) from exc
    except SecurityError as exc:
        raise TemplateError(f"Not allowed in a template: {exc}", line=_error_line(source, exc)) from exc
    except Exception as exc:  # any other Jinja/runtime error
        raise TemplateError(f"Template error: {exc}", line=_error_line(source, exc)) from exc


def _weasyprint_fetcher_class():
    from weasyprint.urls import URLFetcher, URLFetcherResponse

    class AssetFetcher(URLFetcher):
        """Serves only bundled fonts, the logo and small data: URIs."""

        def __init__(self, logo_path: Optional[Path] = None):
            super().__init__(allowed_protocols=("https", "data"), allow_redirects=False)
            self._logo_path = logo_path

        def fetch(self, url, headers=None):
            if url.startswith("data:"):
                if len(url) > MAX_DATA_URI_BYTES * 4 // 3 + 64:
                    raise ValueError("data: URI too large")
                return super().fetch(url, headers)
            if not url.startswith(ASSET_BASE):
                raise ValueError(f"Not allowed in invoice templates: {url}")
            rel = url[len(ASSET_BASE) :].split("?")[0].split("#")[0]
            if rel == "logo" and self._logo_path:
                return URLFetcherResponse(url, body=self._logo_path.read_bytes())
            if rel.startswith("fonts/"):
                font = font_files().get(rel[len("fonts/") :])
                if font is not None:
                    return URLFetcherResponse(url, body=font.read_bytes())
            raise ValueError(f"Not allowed in invoice templates: {url}")

    return AssetFetcher


def font_files() -> Dict[str, Path]:
    """Bundled font files by file name. Paths come from the folder listing, never from a request."""
    if not FONTS_DIR.is_dir():
        return {}
    return {p.name: p for p in FONTS_DIR.iterdir() if p.suffix.lower() in (".ttf", ".otf", ".woff", ".woff2")}


def available_fonts() -> List[str]:
    return sorted(font_files())


def html_to_pdf(html: str, settings=None) -> bytes:
    from weasyprint import HTML  # imported lazily: native deps (pango) are only needed here

    fetcher = _weasyprint_fetcher_class()(logo_path=_logo_path(settings))
    return HTML(string=html, base_url=ASSET_BASE, url_fetcher=fetcher).write_pdf()


def render_invoice_html(source: str, invoice, settings=None, strict: bool = False, sending: bool = False) -> str:
    """``invoice`` may be a quote. Rendered in the client's language, whoever asks for the PDF."""
    from app.utils.i18n_helpers import client_locale

    client = getattr(invoice, "client", None)
    with client_locale(client if hasattr(client, "preferred_language") else None):
        return render_html_source(source, build_context(invoice, settings, sending), strict=strict)


def render_invoice_pdf(source: str, invoice, settings=None, sending: bool = False) -> bytes:
    """``sending``: for the mail that sends the document (see app/utils/portal_links.py)."""
    html = render_invoice_html(source, invoice, settings, sending=sending)
    return html_to_pdf(html, settings)


def validate_template(source: str, invoice, settings=None, build_pdf: bool = True) -> str:
    """Check a template before saving it. Returns the rendered HTML; raises ``TemplateError``."""
    if len((source or "").encode("utf-8")) > MAX_TEMPLATE_BYTES:
        raise TemplateError(f"Template is larger than {MAX_TEMPLATE_BYTES // 1024} KB")
    if not (source or "").strip():
        raise TemplateError("Template is empty")
    html = render_invoice_html(source, invoice, settings, strict=True)
    if build_pdf:
        try:
            html_to_pdf(html, settings)
        except TemplateError:
            raise
        except Exception as exc:
            raise TemplateError(f"PDF could not be built: {exc}") from exc
    return html


def safe_app_logger():
    try:
        return current_app.logger
    except RuntimeError:
        import logging

        return logging.getLogger(__name__)
