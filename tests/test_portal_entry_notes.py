"""The portal shows the client the notes of their time entries."""

from datetime import datetime, timedelta

import pytest

from app import db
from app.models import Project, TimeEntry, User
from app.models.client_time_approval import ClientTimeApproval

NOTES = "Checked the <b>backup</b> server and replaced a disk; the other disks are fine for another year"


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.fixture
def entry(app, client, user, test_client):
    """An entry with notes, seen by a client signed in to the portal."""
    User.query.filter_by(id=user.id).update(
        {"client_portal_enabled": True, "client_id": test_client.id}, synchronize_session=False
    )
    project = Project(name="Support", client_id=test_client.id)
    db.session.add(project)
    db.session.commit()
    start = datetime.now() - timedelta(days=1)
    entry = TimeEntry(
        user_id=user.id, project_id=project.id, start_time=start, end_time=start + timedelta(hours=1), notes=NOTES
    )
    db.session.add(entry)
    db.session.commit()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user.id)
    return entry


@pytest.mark.routes
def test_the_entries_page_shows_the_notes_in_full(client, entry):
    html = client.get("/client-portal/time-entries").get_data(as_text=True)
    assert "Checked the &lt;b&gt;backup&lt;/b&gt; server" in html
    assert "fine for another year" in html
    assert "<b>backup</b>" not in html


@pytest.mark.routes
def test_the_dashboard_shows_the_start_of_the_notes(client, entry):
    html = client.get("/client-portal/dashboard").get_data(as_text=True)
    assert "Checked the &lt;b&gt;backup&lt;/b&gt; server" in html


@pytest.mark.routes
def test_an_approval_shows_the_notes(client, entry, user, test_client):
    db.session.add(
        ClientTimeApproval(
            time_entry_id=entry.id, project_id=entry.project_id, client_id=test_client.id, requested_by=user.id
        )
    )
    db.session.commit()
    html = client.get("/client-portal/approvals").get_data(as_text=True)
    assert "Checked the &lt;b&gt;backup&lt;/b&gt; server" in html
