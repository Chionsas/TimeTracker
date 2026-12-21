"""What a page open in the staff browser, or a reset link someone reads, must not get."""

import base64
import re

import pytest

from app import db
from app.routes.auth import _make_password_reset_token, _verify_password_reset_token


def test_reset_link_does_not_carry_the_password_hash(app, user):
    user.set_password("a long password")
    db.session.commit()
    token = _make_password_reset_token(user)
    payload = token.split(".")[0]
    readable = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode("utf-8", "replace")
    assert user.password_hash not in readable and user.password_hash not in token

    assert _verify_password_reset_token(token, max_age_seconds=3600).id == user.id
    user.set_password("another password")
    db.session.commit()
    assert _verify_password_reset_token(token, max_age_seconds=3600) is None  # used up by the change


class TestSessionCallsProveThemselves:
    @pytest.fixture
    def app_config(self, app_config):
        config = dict(app_config)
        config["WTF_CSRF_ENABLED"] = True  # as in production
        return config

    def test_invoice_unbilled_needs_the_csrf_token_with_a_session(self, app, client, admin_user, test_client):
        """/api/v1 is CSRF-exempt for token callers; this endpoint also takes the browser session."""
        # The token as a page of the app carries it, before the session is a staff one
        page = client.get("/client-portal/login").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
        with client.session_transaction() as sess:
            sess["_user_id"] = str(admin_user.id)
            sess["_fresh"] = True

        url = f"/api/v1/clients/{test_client.id}/invoice-unbilled"
        response = client.post(url)
        assert response.status_code == 400
        assert response.get_json()["error"] == "csrf"

        response = client.post(url, headers={"X-CSRFToken": token})
        assert response.get_json().get("error") != "csrf"


def test_duplicating_is_not_a_link(app, admin_authenticated_client):
    assert admin_authenticated_client.get("/invoices/1/duplicate").status_code == 405
    assert admin_authenticated_client.get("/quotes/1/duplicate").status_code == 405
