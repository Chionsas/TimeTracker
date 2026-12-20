"""Per-client language: client portal default, visitor switch, and text sent to the client."""

import pytest
from flask_babel import get_locale

from app import db
from app.models import Client


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


def _portal_client(test_client, language=None):
    test_client.portal_enabled = True
    test_client.portal_username = "portal-lang"
    test_client.set_portal_password("password123")
    test_client.preferred_language = language
    db.session.commit()
    return test_client.id


def _html_lang(resp):
    return resp.get_data(as_text=True).split('<html lang="', 1)[1].split('"', 1)[0]


@pytest.mark.routes
def test_portal_uses_client_language(app, client, test_client):
    client_id = _portal_client(test_client, "de")
    with client.session_transaction() as sess:
        sess["client_portal_id"] = client_id
    resp = client.get("/client-portal/dashboard")
    assert resp.status_code == 200
    assert _html_lang(resp) == "de"


@pytest.mark.routes
def test_visitor_switch_overrides_client_language_only_in_portal(app, client, test_client):
    client_id = _portal_client(test_client, "de")
    with client.session_transaction() as sess:
        sess["client_portal_id"] = client_id
    resp = client.post("/client-portal/language", data={"language": "fr", "next": "/client-portal/dashboard"})
    assert resp.status_code in (302, 303)
    assert resp.headers["Location"].endswith("/client-portal/dashboard")
    with client.session_transaction() as sess:
        assert sess["portal_language"] == "fr"
        assert "preferred_language" not in sess  # staff UI language untouched
    assert _html_lang(client.get("/client-portal/dashboard")) == "fr"
    assert Client.query.get(client_id).preferred_language == "de"


@pytest.mark.routes
def test_switch_rejects_unknown_language_and_foreign_redirect(app, client, test_client):
    _portal_client(test_client)
    resp = client.post("/client-portal/language", data={"language": "xx", "next": "https://evil.example/"})
    assert resp.status_code in (302, 303)
    assert "evil.example" not in resp.headers["Location"]
    with client.session_transaction() as sess:
        assert "portal_language" not in sess


@pytest.mark.routes
def test_edit_client_saves_language(app, admin_authenticated_client, test_client):
    resp = admin_authenticated_client.post(
        f"/clients/{test_client.id}/edit",
        data={"name": test_client.name, "preferred_language": "de", "prepaid_reset_day": "1"},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 303)
    assert Client.query.get(test_client.id).preferred_language == "de"

    admin_authenticated_client.post(
        f"/clients/{test_client.id}/edit",
        data={"name": test_client.name, "preferred_language": "not-a-language", "prepaid_reset_day": "1"},
    )
    assert Client.query.get(test_client.id).preferred_language is None


@pytest.mark.unit
def test_client_locale_forces_language_only_when_set(app, test_client):
    from app.utils.i18n_helpers import client_locale

    with app.test_request_context(headers={"Accept-Language": "fr"}):
        with client_locale(test_client):
            assert str(get_locale()) == "fr"  # no client language: sender's locale stays
        test_client.preferred_language = "de"
        with client_locale(test_client.id):
            assert str(get_locale()) == "de"


@pytest.mark.unit
def test_client_notification_text_is_built_in_client_language(app, test_client, project, monkeypatch):
    from app.services.client_notification_service import ClientNotificationService

    test_client.preferred_language = "de"
    db.session.commit()
    seen = {}

    def fake_create(self, **kwargs):
        seen["locale"] = str(get_locale())

    monkeypatch.setattr(ClientNotificationService, "create_notification", fake_create)
    with app.test_request_context(headers={"Accept-Language": "fr"}):
        ClientNotificationService().notify_project_milestone(project.id, test_client.id, "M1")
    assert seen["locale"] == "de"


@pytest.mark.routes
def test_portal_shows_notifications_in_visitor_language(app, client, test_client, project):
    from app.models.client_notification import ClientNotification
    from app.services.client_notification_service import ClientNotificationService

    client_id = _portal_client(test_client, "en")
    ClientNotificationService().notify_project_milestone(project.id, client_id, "M1")
    stored = ClientNotification.query.filter_by(client_id=client_id).one()
    assert stored.title == "Milestone Reached: M1"  # email and live push use the client's language

    with client.session_transaction() as sess:
        sess["client_portal_id"] = client_id
    client.post("/client-portal/language", data={"language": "lt", "next": "/client-portal/notifications"})
    html = client.get("/client-portal/notifications").get_data(as_text=True)
    assert "Pasiektas etapas: M1" in html
    assert "Projekto etapas" in html  # type badge
    assert "Milestone Reached" not in html


@pytest.mark.routes
def test_notification_amount_follows_display_locale(app, test_client):
    from flask_babel import force_locale

    from app.models.client_notification import ClientNotification
    from app.services.client_notification_service import ClientNotificationService, _text
    from app.utils.i18n_helpers import N_

    with app.test_request_context():
        ClientNotificationService().create_notification(
            client_id=test_client.id,
            notification_type="invoice_paid",
            title=_text(N_("Invoice Paid: %(invoice_number)s"), invoice_number="INV-1"),
            message=_text(
                N_("Payment of %(amount)s %(currency)s has been received for invoice %(invoice_number)s."),
                amount=1325.0,
                currency="EUR",
                invoice_number="INV-1",
            ),
        )
        stored = ClientNotification.query.filter_by(client_id=test_client.id).one()
        assert "1,325.00 EUR" in stored.message  # not "1325.0"
        with force_locale("lt"):
            assert "1\xa0325,00 EUR" in stored.localized("message")


@pytest.mark.parametrize(
    "count,projects,invoices",
    [
        (1, "projektas", "sąskaita faktūra"),
        (3, "projektai", "sąskaitos faktūros"),
        (10, "projektų", "sąskaitų faktūrų"),
    ],
)
def test_portal_stat_cards_count_nouns_in_lithuanian(app, count, projects, invoices):
    from flask import render_template
    from flask_babel import force_locale

    sections = {"projects": True, "time_entries": True, "invoices": True}
    with app.test_request_context(), force_locale("lt"):
        html = render_template(
            "client_portal/widgets/stats.html",
            portal_sections=sections,
            total_projects=count,
            total_hours=0,
            total_invoices=count,
            unpaid_invoice_amount=0,
            display_currency="EUR",
        )
    assert f">{projects}<" in html
    assert f">{invoices}<" in html
    assert ">val.<" in html
    assert "Iš viso sąskaitų<" in html


@pytest.mark.routes
def test_portal_reports_show_project_status_in_lithuanian(app, client, test_client, project):
    client_id = _portal_client(test_client, "lt")
    project.client_id = client_id
    project.status = "active"
    db.session.commit()
    with client.session_transaction() as sess:
        sess["client_portal_id"] = client_id
    html = client.get("/client-portal/reports").get_data(as_text=True)
    assert ">Aktyvus</span>" in html
    assert ">Active</span>" not in html


@pytest.mark.routes
def test_portal_invoice_filters_are_plural_in_lithuanian(app, client, test_client):
    client_id = _portal_client(test_client, "lt")
    with client.session_transaction() as sess:
        sess["client_portal_id"] = client_id
    html = client.get("/client-portal/invoices").get_data(as_text=True)
    for label in ("Visos", "Apmokėtos", "Neapmokėtos", "Pradelstos"):
        assert f"<span>{label}</span>" in html


@pytest.mark.routes
def test_portal_login_prompts_in_lithuanian(app, client):
    client.post("/client-portal/language", data={"language": "lt", "next": "/client-portal/login"})
    html = client.get("/client-portal/login").get_data(as_text=True)
    assert 'placeholder="Vardas"' in html
    assert 'placeholder="Slaptažodis"' in html
    assert "portal_username" not in html
    assert "Klientų portalas</h2>" in html
    # The bubble on an empty field (app/static/i18n.js).
    assert '"Please fill out this field.": "Šį laukelį reikia užpildyti."' in client.get("/i18n/lt.js").get_data(as_text=True)
    assert 'data-required-message="Būtina įvesti vardą"' in html
    assert 'data-required-message="Būtina įvesti slaptažodį"' in html


@pytest.mark.routes
def test_login_link_names_the_client_language_and_fills_the_name(app, client, test_client):
    """/client-portal/login/<username>: the page in that client's language, the name filled in."""
    _portal_client(test_client, "de")
    resp = client.get("/client-portal/login/Portal-Lang")
    assert resp.status_code == 200
    assert _html_lang(resp) == "de"
    assert 'value="Portal-Lang"' in resp.get_data(as_text=True)
    with client.session_transaction() as sess:
        assert sess["portal_language"] == "de"
    # The visit stays in that language, and the form still posts to the plain login address.
    resp = client.get("/client-portal/login")
    assert _html_lang(resp) == "de"
    assert 'action="/client-portal/login"' in resp.get_data(as_text=True)


@pytest.mark.routes
def test_login_link_with_unknown_name_looks_like_a_client_without_language(app, client, test_client):
    _portal_client(test_client)  # a client with no language of their own
    for name in ("portal-lang", "nobody"):
        resp = client.get(f"/client-portal/login/{name}")
        assert _html_lang(resp) == "en"
        assert f'value="{name}"' in resp.get_data(as_text=True)
        with client.session_transaction() as sess:
            assert "portal_language" not in sess


@pytest.mark.routes
def test_portal_ignores_browser_language_for_the_default(app, client, monkeypatch):
    """An operating system set to English does not turn the portal English."""
    monkeypatch.setitem(app.config, "BABEL_DEFAULT_LOCALE", "lt")
    resp = client.get("/client-portal/login", headers={"Accept-Language": "en-US,en;q=0.9"})
    assert _html_lang(resp) == "lt"
    assert 'placeholder="Vardas"' in resp.get_data(as_text=True)


@pytest.mark.routes
def test_password_setup_link_comes_in_client_language(app, client, test_client):
    _portal_client(test_client, "de")
    token = test_client.generate_password_setup_token()
    db.session.commit()
    resp = client.get(f"/client-portal/set-password?token={token}")
    assert resp.status_code == 200
    assert _html_lang(resp) == "de"
