"""A document shared with the client downloads from where the staff upload put it."""

import os

import pytest

from app import db
from app.models import ClientAttachment, User


@pytest.mark.routes
def test_client_downloads_a_shared_attachment(app, client, user, test_client, monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)
    User.query.filter_by(id=user.id).update(
        {"client_portal_enabled": True, "client_id": test_client.id}, synchronize_session=False
    )
    # As clients.upload_client_attachment stores it: under <project root>/uploads, outside app/static
    folder = os.path.join(app.root_path, "..", "uploads", "client_attachments")
    os.makedirs(folder, exist_ok=True)
    name = f"{test_client.id}_portal_test_offer.txt"
    path = os.path.join(folder, name)
    with open(path, "w") as fh:
        fh.write("the offer")
    try:
        attachment = ClientAttachment(
            client_id=test_client.id,
            filename=name,
            original_filename="offer.txt",
            file_path=f"uploads/client_attachments/{name}",
            file_size=9,
            uploaded_by=user.id,
            is_visible_to_client=True,
        )
        db.session.add(attachment)
        db.session.commit()
        with client.session_transaction() as sess:
            sess["_user_id"] = str(user.id)

        response = client.get(f"/client-portal/documents/{attachment.id}/download")
        assert response.status_code == 200
        assert response.get_data(as_text=True) == "the offer"
    finally:
        os.remove(path)
