"""
API v1 - Client legal entities sub-blueprint: who a client's invoices are billed to.
Routes under /api/v1/clients/<id>/legal-entities.
"""

from flask import Blueprint, g, jsonify, request

from app import db
from app.models import Client, ClientEntity
from app.models.client_entity import STATUSES
from app.routes.api_v1_common import _require_module_enabled_for_api
from app.utils.api_auth import require_api_token
from app.utils.api_object_auth import require_client_access
from app.utils.api_responses import error_response, not_found_response, validation_error_response
from app.utils.client_entities import MODULE_ID
from app.utils.db import safe_commit

api_v1_client_entities_bp = Blueprint("api_v1_client_entities", __name__, url_prefix="/api/v1")

_FIELDS = {
    "legal_name": 255,
    "registration_number": 100,
    "vat_number": 100,
    "country": 2,
    "address": None,
    "email": 200,
}


def _to_dict(entity):
    return {
        "id": entity.id,
        "client_id": entity.client_id,
        **{field: getattr(entity, field) for field in _FIELDS},
        "status": entity.status,
    }


def _blocked(client_id, *, edit=False):
    """The error response when the module is off or this user has no such client, else None."""
    blocked = _require_module_enabled_for_api(MODULE_ID)
    if blocked:
        return blocked
    if db.session.get(Client, client_id) is None:
        return not_found_response("Client", client_id)
    return require_client_access(client_id, edit=edit)


def _fill(entity, data):
    """Copy the sent fields into the entity; {field: [error]} for the wrong ones."""
    errors = {}
    for field, longest in _FIELDS.items():
        if field not in data:
            continue
        value = data[field]
        if value is not None and not isinstance(value, str):
            errors[field] = [f"{field} must be a string"]
            continue
        value = (value or "").strip() or None
        if value and longest and len(value) > longest:
            errors[field] = [f"{field} must be at most {longest} characters"]
        elif field == "country" and value and (len(value) != 2 or not value.isalpha()):
            errors[field] = ["country must be an ISO 3166-1 alpha-2 code"]
        elif field == "legal_name" and not value:
            errors[field] = ["Legal name is required"]
        else:
            setattr(entity, field, value.upper() if field == "country" and value else value)
    if "status" in data:
        if data["status"] in STATUSES:
            entity.status = data["status"]
        else:
            errors["status"] = [f"status must be one of: {', '.join(STATUSES)}"]
    return errors


def _entity(client_id, entity_id):
    return ClientEntity.query.filter_by(id=entity_id, client_id=client_id).first()


@api_v1_client_entities_bp.route("/clients/<int:client_id>/legal-entities", methods=["GET"])
@require_api_token("read:clients")
def list_client_entities(client_id):
    """List a client's legal entities, archived ones too."""
    err = _blocked(client_id)
    if err:
        return err
    entities = ClientEntity.query.filter_by(client_id=client_id).order_by(ClientEntity.legal_name).all()
    return jsonify({"legal_entities": [_to_dict(e) for e in entities]})


@api_v1_client_entities_bp.route("/clients/<int:client_id>/legal-entities", methods=["POST"])
@require_api_token("write:clients")
def create_client_entity(client_id):
    """Add a legal entity to a client."""
    err = _blocked(client_id, edit=True)
    if err:
        return err
    entity = ClientEntity(client_id=client_id, status="active")
    errors = _fill(entity, {"legal_name": None, **(request.get_json() or {})})
    if errors:
        return validation_error_response(errors=errors, message="Invalid legal entity")
    db.session.add(entity)
    if not safe_commit("api_client_entity_create", {"client_id": client_id, "user_id": g.api_user.id}):
        return error_response("Could not save the legal entity", status_code=500)
    return jsonify({"message": "Legal entity created successfully", "legal_entity": _to_dict(entity)}), 201


@api_v1_client_entities_bp.route(
    "/clients/<int:client_id>/legal-entities/<int:entity_id>", methods=["PUT", "PATCH", "DELETE"]
)
@require_api_token("write:clients")
def change_client_entity(client_id, entity_id):
    """Update a legal entity (``status``: active or archived), or delete one no invoice uses."""
    err = _blocked(client_id, edit=True)
    if err:
        return err
    entity = _entity(client_id, entity_id)
    if entity is None:
        return not_found_response("Legal entity", entity_id)
    if request.method == "DELETE":
        if entity.is_used():
            return error_response("Used on invoices, archive it instead", status_code=409, error_code="entity_in_use")
        db.session.delete(entity)
        message, body = "Legal entity deleted successfully", {}
    else:
        errors = _fill(entity, request.get_json() or {})
        if errors:
            db.session.rollback()
            return validation_error_response(errors=errors, message="Invalid legal entity")
        message, body = "Legal entity updated successfully", {"legal_entity": _to_dict(entity)}
    if not safe_commit("api_client_entity_change", {"client_entity_id": entity_id, "user_id": g.api_user.id}):
        return error_response("Could not save the legal entity", status_code=500)
    return jsonify({"message": message, **body})
