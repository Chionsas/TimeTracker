"""Staff decide whether the client sees a quote; the client hears of it once, when it starts being shown."""

import io

import pytest

from app import db
from app.models import Quote
from app.models.client_notification import ClientNotification


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


def _quote(test_client, admin_user, visible=False, status="draft"):
    quote = Quote(
        quote_number=Quote.generate_quote_number(),
        client_id=test_client.id,
        title="Website",
        created_by=admin_user.id,
        status=status,
    )
    quote.visible_to_client = visible
    db.session.add(quote)
    db.session.commit()
    return quote


def _edit(staff, quote, visible):
    data = {"title": quote.title, "client_id": str(quote.client_id), "tax_rate": "0", "currency_code": "EUR"}
    if visible:
        data["visible_to_client"] = "on"
    return staff.post(f"/quotes/{quote.id}/edit", data=data)


def _notifications(test_client):
    return ClientNotification.query.filter_by(client_id=test_client.id, type="quote_available").count()


def _visible(quote):
    db.session.expire_all()
    return db.session.get(Quote, quote.id).visible_to_client


@pytest.mark.routes
def test_the_forms_offer_the_checkbox_set_from_the_quote(admin_authenticated_client, test_client, admin_user):
    quote = _quote(test_client, admin_user, visible=True)

    edit = admin_authenticated_client.get(f"/quotes/{quote.id}/edit").get_data(as_text=True)
    create = admin_authenticated_client.get("/quotes/create").get_data(as_text=True)

    assert 'name="visible_to_client" checked' in edit
    assert 'name="visible_to_client"' in create


@pytest.mark.routes
def test_showing_a_quote_by_edit_tells_the_client_once(admin_authenticated_client, test_client, admin_user):
    quote = _quote(test_client, admin_user)

    _edit(admin_authenticated_client, quote, visible=True)
    _edit(admin_authenticated_client, quote, visible=True)

    assert _visible(quote)
    assert _notifications(test_client) == 1


@pytest.mark.routes
def test_unticking_the_box_hides_the_quote_without_a_notification(admin_authenticated_client, test_client, admin_user):
    quote = _quote(test_client, admin_user, visible=True)

    _edit(admin_authenticated_client, quote, visible=False)

    assert not _visible(quote)
    assert _notifications(test_client) == 0


@pytest.mark.routes
def test_a_quote_created_visible_tells_the_client(admin_authenticated_client, test_client):
    admin_authenticated_client.post(
        "/quotes/create",
        data={"client_id": str(test_client.id), "title": "Shown at once", "visible_to_client": "on"},
    )

    quote = Quote.query.filter_by(title="Shown at once").one()
    assert quote.visible_to_client
    assert _notifications(test_client) == 1


@pytest.mark.routes
def test_sending_a_quote_shows_it_and_tells_the_client(admin_authenticated_client, test_client, admin_user):
    quote = _quote(test_client, admin_user)

    admin_authenticated_client.post(f"/quotes/{quote.id}/send")

    assert _visible(quote)
    assert _notifications(test_client) == 1


@pytest.mark.routes
def test_sending_an_already_shown_quote_does_not_tell_the_client_again(
    admin_authenticated_client, test_client, admin_user
):
    quote = _quote(test_client, admin_user, visible=True)

    admin_authenticated_client.post(f"/quotes/{quote.id}/send")

    assert _notifications(test_client) == 0


@pytest.mark.routes
def test_bulk_mark_sent_shows_and_tells_once_per_quote(admin_authenticated_client, test_client, admin_user):
    first = _quote(test_client, admin_user)
    second = _quote(test_client, admin_user)

    admin_authenticated_client.post(
        "/quotes/bulk_action", data={"action": "mark_sent", "quote_ids[]": [str(first.id), str(second.id)]}
    )

    assert _visible(first) and _visible(second)
    assert _notifications(test_client) == 2


@pytest.mark.routes
def test_a_visible_attachment_on_a_hidden_quote_is_no_new_quote(admin_authenticated_client, test_client, admin_user):
    quote = _quote(test_client, admin_user)

    admin_authenticated_client.post(
        f"/quotes/{quote.id}/attachments/upload",
        data={"file": (io.BytesIO(b"%PDF-1.4"), "terms.pdf"), "is_visible_to_client": "true"},
        content_type="multipart/form-data",
    )

    assert not _visible(quote)
    assert _notifications(test_client) == 0
