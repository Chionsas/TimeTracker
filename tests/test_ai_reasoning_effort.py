"""AI_REASONING_EFFORT reaches the provider payload only when configured."""

import pytest

from app.models import Settings
from app.services import llm_service
from app.services.llm_service import AIProviderConfig, LLMService

pytestmark = [pytest.mark.unit]


def _config(**overrides):
    values = dict(
        enabled=True,
        provider="ollama",
        base_url="http://ollama.test:11434",
        model="gemma4:12b",
        api_key="",
        api_key_set=False,
        timeout_seconds=30,
        context_limit=40,
        system_prompt="",
    )
    values.update(overrides)
    return AIProviderConfig(**values)


class _Response:
    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": "ok"}}]}


@pytest.fixture
def captured(monkeypatch):
    sent = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        sent["url"] = url
        sent["payload"] = json
        return _Response()

    monkeypatch.setattr(llm_service.requests, "post", fake_post)
    return sent


def test_payload_omits_reasoning_effort_by_default(captured):
    LLMService(_config())._chat_completion([{"role": "user", "content": "hi"}])
    assert "reasoning_effort" not in captured["payload"]


def test_payload_carries_configured_reasoning_effort(captured):
    LLMService(_config(reasoning_effort="none"))._chat_completion([{"role": "user", "content": "hi"}])
    assert captured["payload"]["reasoning_effort"] == "none"
    assert captured["url"] == "http://ollama.test:11434/v1/chat/completions"


def test_settings_read_reasoning_effort_from_app_config(app):
    with app.app_context():
        app.config["AI_REASONING_EFFORT"] = " None "
        assert Settings.get_settings().get_ai_config()["reasoning_effort"] == "none"
        app.config["AI_REASONING_EFFORT"] = ""
        assert Settings.get_settings().get_ai_config()["reasoning_effort"] == ""
