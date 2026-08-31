import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import AppConfig, EnvironmentSettings
from app.db import Database
from app.main import create_app
from app.services.model_client import FakeModelClient, HttpModelClient


@pytest.mark.parametrize("thinking_mode", [None, "disabled", "enabled"])
def test_completion_sends_optional_thinking_mode(monkeypatch, thinking_mode) -> None:
    requests = []

    def post(client, url, *, headers, json):
        requests.append((url, headers, json))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    monkeypatch.setattr(httpx.Client, "post", post)
    client = HttpModelClient(
        base_url="https://api.deepseek.com/",
        api_key="test-key-not-real",
        model_name="deepseek-v4-flash",
        timeout_seconds=60,
        thinking_mode=thinking_mode,
    )
    content, input_tokens, output_tokens = client._request_completion(
        'Return JSON: {"ok": true}', {"message": "fictional test"}
    )
    assert json.loads(content) == {"ok": True}
    assert (input_tokens, output_tokens) == (10, 5)
    assert len(requests) == 1
    url, headers, body = requests[0]
    assert url == "https://api.deepseek.com/chat/completions"
    assert headers == {"Authorization": "Bearer test-key-not-real"}
    assert body["model"] == "deepseek-v4-flash"
    assert body["response_format"] == {"type": "json_object"}
    if thinking_mode is None:
        assert "thinking" not in body
    else:
        assert body["thinking"] == {"type": thinking_mode}


def test_default_client_keeps_provider_neutral_request(monkeypatch) -> None:
    requests = []

    def post(client, url, *, headers, json):
        requests.append(json)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    monkeypatch.setattr(httpx.Client, "post", post)
    client = HttpModelClient("https://model.example.com/v1", "test-key", "model", 15)
    client._request_completion("Return JSON", {})
    assert "thinking" not in requests[0]


def test_thinking_mode_is_loaded_from_environment(monkeypatch) -> None:
    monkeypatch.setenv("MODEL_THINKING_MODE", "disabled")
    settings = EnvironmentSettings(_env_file=None, session_secret="test-secret")
    assert settings.model_thinking_mode == "disabled"
    assert settings.to_app_config().model_thinking_mode == "disabled"


def test_invalid_thinking_mode_is_rejected() -> None:
    with pytest.raises(ValidationError, match="model_thinking_mode"):
        AppConfig(
            database_url="sqlite://",
            session_secret="test-secret",
            frontend_origin="http://localhost:3000",
            model_thinking_mode="invalid",
        )


def test_app_passes_thinking_mode_to_real_client(monkeypatch, tmp_path) -> None:
    captured = {}

    def real_client(**kwargs):
        captured.update(kwargs)
        return FakeModelClient()

    monkeypatch.setattr("app.main.HttpModelClient", real_client)
    database_url = f"sqlite:///{tmp_path / 'model-config.db'}"
    Database(database_url).create_schema()
    app = create_app(
        AppConfig(
            database_url=database_url,
            session_secret="test-secret",
            frontend_origin="http://localhost:3000",
            model_base_url="https://api.deepseek.com",
            model_api_key="test-key-not-real",
            model_name="deepseek-v4-flash",
            model_thinking_mode="disabled",
            model_timeout_seconds=60,
        )
    )
    with TestClient(app) as client:
        assert client.get("/api/v1/health").status_code == 200
    assert captured["thinking_mode"] == "disabled"
    assert captured["timeout_seconds"] == 60
