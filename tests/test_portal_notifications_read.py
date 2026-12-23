"""Notifications are marked read in place (no reload) and by opening the page they link to."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app import db
from app.models import Client, Invoice, Project, User
from app.models.client_notification import ClientNotification

XHR = {"X-Requested-With": "XMLHttpRequest"}


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.fixture
def portal_client(app, client, user, test_client):
    User.query.filter_by(id=user.id).update(
        {"client_portal_enabled": True, "client_id": test_client.id}, synchronize_session=False
    )
    db.session.commit()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user.id)
    return client


def _notification(client_id, link_url=None, title="Test"):
    notification = ClientNotification(
        client_id=client_id, type="general", title=title, message="Test notification", link_url=link_url
    )
    db.session.add(notification)
    db.session.commit()
    return notification.id


def _is_read(notification_id):
    db.session.expire_all()
    return db.session.get(ClientNotification, notification_id).is_read


@pytest.mark.routes
def test_marking_one_read_from_the_script_answers_with_the_unread_count(portal_client, test_client):
    first = _notification(test_client.id)
    _notification(test_client.id)

    response = portal_client.post(f"/client-portal/notifications/{first}/read", headers=XHR)

    assert response.status_code == 200
    assert response.get_json() == {"success": True, "unread": 1}
    assert _is_read(first)


@pytest.mark.routes
def test_marking_another_clients_notification_from_the_script_is_not_found(portal_client, test_client):
    other = Client(name="Other Client", email="other@example.com")
    db.session.add(other)
    db.session.commit()
    theirs = _notification(other.id)

    response = portal_client.post(f"/client-portal/notifications/{theirs}/read", headers=XHR)

    assert response.status_code == 404
    assert response.get_json() == {"success": False}
    assert not _is_read(theirs)


@pytest.mark.routes
def test_marking_all_read_from_the_script_answers_with_json(portal_client, test_client):
    ids = [_notification(test_client.id) for _ in range(3)]

    response = portal_client.post("/client-portal/notifications/mark-all-read", headers=XHR)

    assert response.status_code == 200
    assert response.get_json() == {"success": True, "count": 3, "unread": 0}
    assert all(_is_read(i) for i in ids)


@pytest.mark.routes
def test_without_the_script_the_forms_still_redirect(portal_client, test_client):
    notification = _notification(test_client.id)

    one = portal_client.post(f"/client-portal/notifications/{notification}/read")
    every = portal_client.post("/client-portal/notifications/mark-all-read")

    assert one.status_code in (302, 303)
    assert every.status_code in (302, 303)
    assert _is_read(notification)


@pytest.mark.routes
def test_the_page_carries_the_hooks_of_the_script(portal_client, test_client):
    _notification(test_client.id)

    html = portal_client.get("/client-portal/notifications").get_data(as_text=True)

    assert "data-notification-card" in html
    assert "data-mark-read" in html
    assert "data-mark-all-read" in html
    assert "X-Requested-With" in html
    # the empty state is there for the script, hidden while the list isn't empty
    assert "data-notifications-empty" in html


def _invoice(client, user, number):
    project = Project.query.filter_by(client_id=client.id).first()
    if project is None:
        project = Project(name=f"Project {client.name}", client_id=client.id)
        db.session.add(project)
        db.session.flush()
    invoice = Invoice(
        invoice_number=number,
        project_id=project.id,
        client_name=client.name,
        client_id=client.id,
        due_date=date.today() + timedelta(days=30),
        created_by=user.id,
        total_amount=Decimal("100.00"),
    )
    invoice.status = "sent"
    db.session.add(invoice)
    db.session.commit()
    return invoice


@pytest.mark.routes
def test_opening_an_invoice_marks_its_notifications_read(portal_client, test_client, user):
    _invoice(test_client, user, "INV 0042")
    # stored percent-encoded, as the service builds it; the request path comes decoded
    about_it = _notification(test_client.id, link_url="/client-portal/invoices/INV%200042")
    unrelated = _notification(test_client.id, link_url="/client-portal/projects")

    page = portal_client.get("/client-portal/invoices/INV 0042")

    assert page.status_code == 200
    assert _is_read(about_it)
    assert not _is_read(unrelated)
    # this very page's badge already counts it out
    assert "data-unread-badge>1<" in page.get_data(as_text=True)


@pytest.mark.routes
def test_another_clients_notification_for_the_same_path_stays_unread(portal_client, test_client):
    other = Client(name="Other Client", email="other@example.com")
    db.session.add(other)
    db.session.commit()
    theirs = _notification(other.id, link_url="/client-portal/projects")

    portal_client.get("/client-portal/projects")

    assert not _is_read(theirs)


@pytest.mark.routes
def test_the_menu_badges_are_there_hidden_at_zero_for_the_live_update(portal_client):
    html = portal_client.get("/client-portal/dashboard").get_data(as_text=True)

    # desktop menu and mobile menu: there for the socket's count to show
    assert html.count("data-unread-badge hidden>0<") == 2
    assert "portal-notification-badge" not in html
