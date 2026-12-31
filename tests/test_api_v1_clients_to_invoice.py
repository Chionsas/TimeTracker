"""The API takes a new client all the way to a draft invoice, and refuses what the invoice form refuses."""

import pytest

from app import db
from app.models import ApiToken, AuditLog, Client, ClientEntity, Invoice
from app.models.client_notification import ClientNotification
from app.services.invoice_service import InvoiceService
from app.utils import billing_entities as billing

pytestmark = [pytest.mark.api, pytest.mark.integration]


@pytest.fixture
def modules_on(monkeypatch):
    monkeypatch.setattr("app.utils.module_registry.ModuleRegistry.is_enabled", lambda *a, **k: True)


@pytest.fixture
def api(client, admin_user, modules_on):
    token, plain = ApiToken.create_token(user_id=admin_user.id, name="test", scopes="admin:all")
    db.session.add(token)
    db.session.commit()

    def call(method, path, body=None):
        response = client.open(f"/api/v1{path}", method=method, json=body, headers={"Authorization": f"Bearer {plain}"})
        return response.status_code, response.get_json()

    return call


def _entity(api, client_id, name="VšĮ „Pavyzdys“"):
    code, body = api(
        "POST",
        f"/clients/{client_id}/legal-entities",
        {"legal_name": name, "registration_number": "123456789", "country": "lt", "address": "Gatvė 1\n12345 Kaunas"},
    )
    assert code == 201
    return body["legal_entity"]


def _body(project, **more):
    return {
        "project_id": project.id,
        "client_id": project.client_id,
        "client_name": "Test Client Corp",
        "due_date": "2026-12-17",
        **more,
    }


def test_a_client_is_created_with_all_its_details(api):
    details = {
        "description": "Websites",
        "contact_person": "Jane Doe",
        "street": "Gatvė 1",
        "postcode": "12345",
        "city": "Kaunas",
        "country": "LT",
        "vat_id": "LT123",
        "preferred_language": "lt",
    }
    code, body = api("POST", "/clients", {"name": "New", **details})
    assert code == 201
    saved = db.session.get(Client, body["client"]["id"])
    assert {field: getattr(saved, field) for field in details} == details
    assert {field: body["client"][field] for field in details} == details

    code, body = api("PATCH", f"/clients/{saved.id}", {"city": " Vilnius ", "vat_id": None})
    assert (code, body["client"]["city"], body["client"]["vat_id"]) == (200, "Vilnius", None)


@pytest.mark.parametrize("wrong", [{"country": "Lithuania"}, {"preferred_language": "xx"}, {"city": 5}])
def test_wrong_client_details_are_refused(api, test_client, wrong):
    assert api("POST", "/clients", {"name": "New", **wrong})[0] == 400
    assert Client.query.filter_by(name="New").first() is None
    assert api("PATCH", f"/clients/{test_client.id}", wrong)[0] == 400


def test_legal_entities(api, test_client):
    entity = _entity(api, test_client.id)
    assert (entity["country"], entity["status"]) == ("LT", "active")
    path = f"/clients/{test_client.id}/legal-entities"
    assert api("POST", path, {"registration_number": "1"})[0] == 400
    assert api("POST", "/clients/99999/legal-entities", {"legal_name": "X"})[0] == 404
    assert api("PATCH", f"{path}/{entity['id']}", {"legal_name": ""})[0] == 400
    code, body = api("PATCH", f"{path}/{entity['id']}", {"vat_number": "LT1", "status": "archived"})
    assert (code, body["legal_entity"]["vat_number"], body["legal_entity"]["status"]) == (200, "LT1", "archived")
    assert [e["id"] for e in api("GET", path)[1]["legal_entities"]] == [entity["id"]]
    assert api("DELETE", f"{path}/{entity['id']}")[0] == 200
    assert api("GET", path)[1]["legal_entities"] == []


def test_an_invoice_is_billed_to_the_legal_entity(api, project):
    entity = _entity(api, project.client_id)
    code, body = api("POST", "/invoices", _body(project, invoice_number="A-1"))
    assert (code, body["invoice"]["client_entity_id"]) == (201, entity["id"])  # the only one, as in the form
    invoice = db.session.get(Invoice, body["invoice"]["id"])
    assert invoice.buyer_snapshot["legal_name"] == "VšĮ „Pavyzdys“"
    assert api("DELETE", f"/clients/{project.client_id}/legal-entities/{entity['id']}")[0] == 409

    code, body = api("PATCH", f"/invoices/{invoice.id}", {"client_entity_id": None})
    assert (code, body["invoice"]["client_entity_id"]) == (200, None)
    code, body = api("PATCH", f"/invoices/{invoice.id}", {"client_entity_id": entity["id"]})
    assert (code, body["invoice"]["client_entity_id"]) == (200, entity["id"])

    InvoiceService().transition_status(invoice, "issued")
    db.session.commit()
    assert api("PATCH", f"/invoices/{invoice.id}", {"client_entity_id": None})[0] == 409


def test_another_clients_legal_entity_is_refused(api, project):
    other = Client(name="Other")
    db.session.add(other)
    db.session.commit()
    entity = _entity(api, other.id)
    assert api("POST", "/invoices", _body(project, client_entity_id=entity["id"]))[0] == 400
    assert api("POST", "/invoices", _body(project, client_entity_id=99999))[0] == 400
    assert Invoice.query.count() == 0


def test_a_number_in_use_is_refused(api, project):
    assert api("POST", "/invoices", _body(project, invoice_number="A-1"))[0] == 201
    code, body = api("POST", "/invoices", _body(project, invoice_number=" A-1 "))
    assert (code, body["error_code"]) == (409, "duplicate_invoice_number")
    assert Invoice.query.count() == 1


def test_a_wrong_date_is_refused(api, project):
    invoice_id = api("POST", "/invoices", _body(project, issue_date="2026-12-17"))[1]["invoice"]["id"]
    for field in ("issue_date", "due_date"):
        assert api("PATCH", f"/invoices/{invoice_id}", {field: "17.12.2026"})[0] == 400
        assert api("POST", "/invoices", _body(project, **{field: "17.12.2026"}))[0] == 400


def test_the_audit_log_names_the_token_user(api, admin_user, monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: True)
    client_id = api("POST", "/clients", {"name": "New"})[1]["client"]["id"]
    entry = AuditLog.query.filter_by(entity_type="Client", entity_id=client_id, action="created").one()
    assert entry.user_id == admin_user.id


def test_the_client_hears_of_an_invoice_when_it_is_issued(api, project):
    invoice_id = api("POST", "/invoices", _body(project, invoice_number="A-1"))[1]["invoice"]["id"]
    api("PUT", f"/invoices/{invoice_id}/items", {"items": [{"description": "Work", "quantity": 2, "unit_price": 30}]})
    assert ClientNotification.query.count() == 0
    InvoiceService().transition_status(db.session.get(Invoice, invoice_id), "issued")
    db.session.commit()
    billing.send_issue_notifications()  # what the end of the request does
    notice = ClientNotification.query.one()
    assert "A-1" in notice.title and "60.00" in notice.message


def test_a_time_entry_change_takes_a_reason(api, project):
    day = {"start_time": "2026-12-17T12:00:00", "end_time": "2026-12-17T14:00:00"}
    entry_id = api("POST", "/time-entries", {"project_id": project.id, **day})[1]["time_entry"]["id"]
    code, body = api("PATCH", f"/time-entries/{entry_id}", {"notes": "At the event", "reason": "The place was missing"})
    assert (code, body["time_entry"]["notes"]) == (200, "At the event")
