"""Portal project pages are named by the project's code, else by an HMAC token: never the row id."""

from datetime import datetime, timedelta

import pytest

from app import db
from app.models import Client, Issue, Project, TimeEntry, User


@pytest.fixture(autouse=True)
def disable_audit_logging(monkeypatch):
    monkeypatch.setattr("app.utils.audit.check_audit_table_exists", lambda force_check=False: False)


@pytest.fixture
def portal_client(app, client, user, test_client):
    User.query.filter_by(id=user.id).update(
        {"client_portal_enabled": True, "client_id": test_client.id}, synchronize_session=False
    )
    test_client.portal_issues_enabled = True
    db.session.commit()
    with client.session_transaction() as sess:
        sess["_user_id"] = str(user.id)
    return client


def _project(client, name, code=None):
    project = Project(name=name, client_id=client.id, code=code)
    db.session.add(project)
    db.session.commit()
    return project


def _entry(user, project, days_ago):
    start = datetime.now() - timedelta(days=days_ago, hours=2)
    entry = TimeEntry(user_id=user.id, project_id=project.id, start_time=start, end_time=start + timedelta(hours=1))
    db.session.add(entry)
    db.session.commit()
    return entry


@pytest.mark.models
def test_the_token_tells_nothing_about_the_row_id(app, test_client):
    first = _project(test_client, "First")
    second = _project(test_client, "Second")
    assert first.portal_key == first.portal_token
    assert first.portal_token != second.portal_token
    assert len(first.portal_token) == 12
    assert str(first.id) != first.portal_token
    # Stable for the same secret, different with another.
    token = first.portal_token
    assert first.portal_token == token
    app.secret_key = "another secret"
    assert first.portal_token != token


@pytest.mark.models
def test_a_code_names_the_project_and_a_slash_becomes_a_dash(app, test_client):
    assert _project(test_client, "Website", code="2mm/web").portal_key == "2MM-WEB"


@pytest.mark.routes
def test_projects_page_links_by_code_or_token(app, portal_client, test_client):
    coded = _project(test_client, "Website", code="WEB")
    plain = _project(test_client, "Logo")

    html = portal_client.get("/client-portal/projects").get_data(as_text=True)
    assert "/client-portal/projects/WEB/comments" in html
    assert "project=WEB" in html
    assert f"/client-portal/projects/{plain.portal_token}/comments" in html
    assert f"project={plain.portal_token}" in html
    for project in (coded, plain):
        assert f"/client-portal/projects/{project.id}/comments" not in html
        assert f"project_id={project.id}" not in html


@pytest.mark.routes
def test_comments_open_by_code_and_by_token(app, portal_client, test_client):
    coded = _project(test_client, "Website", code="WEB")
    plain = _project(test_client, "Logo")

    assert portal_client.get("/client-portal/projects/WEB/comments").status_code == 200
    assert portal_client.get(f"/client-portal/projects/{plain.portal_token}/comments").status_code == 200

    # A token link from before the project got its code keeps working: it moves to the code.
    response = portal_client.get(f"/client-portal/projects/{coded.portal_token}/comments")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/client-portal/projects/WEB/comments")


@pytest.mark.routes
def test_a_comment_posted_by_token_lands_on_the_project(app, portal_client, test_client):
    plain = _project(test_client, "Logo")
    response = portal_client.post(f"/client-portal/projects/{plain.portal_token}/comments", data={"comment": "Hi"})
    assert response.status_code == 302
    assert response.headers["Location"].endswith(f"/client-portal/projects/{plain.portal_token}/comments")


@pytest.mark.routes
def test_row_ids_lead_to_the_list_whoever_owns_them(app, portal_client, test_client):
    mine = _project(test_client, "Mine")
    other = Client(name="Other Client")
    db.session.add(other)
    db.session.commit()
    theirs = _project(other, "Theirs")

    for row_id in (mine.id, theirs.id, 999999):
        response = portal_client.get(f"/client-portal/projects/{row_id}/comments")
        assert response.status_code == 302
        assert response.headers["Location"].endswith("/client-portal/projects")


@pytest.mark.routes
def test_another_clients_project_is_not_found_by_code_or_token(app, portal_client, test_client):
    other = Client(name="Other Client")
    db.session.add(other)
    db.session.commit()
    theirs = _project(other, "Theirs", code="THEIRS")
    theirs_plain = _project(other, "Theirs too")

    for key in ("THEIRS", theirs.portal_token, theirs_plain.portal_token):
        assert portal_client.get(f"/client-portal/projects/{key}/comments").status_code == 404


@pytest.mark.routes
def test_time_entries_filter_by_key_and_ignore_row_ids(app, portal_client, user, test_client):
    web = _project(test_client, "Website", code="WEB")
    logo = _project(test_client, "Logo")
    _entry(user, web, 1)
    _entry(user, logo, 2)

    page = portal_client.get(f"/client-portal/time-entries?project={logo.portal_token}")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert f'value="{logo.portal_token}" selected' in html
    assert 'value="WEB"' in html
    assert f'value="{web.id}"' not in html

    # An old ?project_id= is not looked up: nothing is filtered or selected.
    html = portal_client.get(f"/client-portal/time-entries?project_id={web.id}").get_data(as_text=True)
    assert " selected>" not in html.split('id="project"')[1].split("</select>")[0]


@pytest.mark.routes
def test_new_issue_names_its_project_by_key(app, portal_client, test_client):
    plain = _project(test_client, "Logo")
    other = Client(name="Other Client")
    db.session.add(other)
    db.session.commit()
    theirs = _project(other, "Theirs")

    form = portal_client.get("/client-portal/issues/new").get_data(as_text=True)
    assert f'value="{plain.portal_token}"' in form
    assert f'value="{plain.id}"' not in form

    response = portal_client.post(
        "/client-portal/issues/new", data={"title": "Broken", "project": plain.portal_token, "priority": "medium"}
    )
    assert response.status_code == 302
    assert Issue.query.filter_by(title="Broken").one().project_id == plain.id

    response = portal_client.post(
        "/client-portal/issues/new", data={"title": "Sneaky", "project": theirs.portal_token, "priority": "medium"}
    )
    assert response.status_code == 200
    assert Issue.query.filter_by(title="Sneaky").count() == 0
