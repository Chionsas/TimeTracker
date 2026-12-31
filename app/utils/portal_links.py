"""Where a client finds an invoice or a quote in the client portal, for the PDF and the mail."""

from urllib.parse import quote as url_quote


def portal_path(document, sending=False) -> str:
    """Path of the document's portal page, or "" when its client can't open it there.

    They can when they have a portal login, their portal shows that section, and the document is one
    the portal lists. ``sending``: the PDF is made for the mail that sends the document, which turns
    a draft into one the portal lists.
    """
    from app.routes.client_portal import get_portal_sections
    from app.services.invoice_time_service import ISSUED_STATUSES

    client = getattr(document, "client", None)
    if not getattr(client, "has_portal_access", None) or not client.is_active:
        return ""
    drafted = sending and document.status == "draft"
    if hasattr(document, "quote_number"):
        section = "quotes"
        listed = document.visible_to_client or (drafted and document.can_be_sent)
    else:
        section = "invoices"
        listed = document.status in ISSUED_STATUSES or drafted
    if not listed or not get_portal_sections(client)[section]:
        return ""
    return f"/client-portal/{section}/{url_quote(document.url_number, safe='')}"
