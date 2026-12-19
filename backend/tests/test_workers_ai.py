from unittest.mock import patch

import httpx
import pytest

from app.agents.llm_client import LLMClient
from app.core.config import settings


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "cloudflare")
    monkeypatch.setattr(settings, "CLOUDFLARE_ACCOUNT_ID", "a" * 32)
    monkeypatch.setattr(settings, "CLOUDFLARE_API_TOKEN", "test-token")
    return LLMClient()


def test_cloudflare_chat(client):
    with patch("app.agents.llm_client.httpx.post") as post:
        post.return_value.json.return_value = {"choices": [{"message": {"content": "നമസ്കാരം"}}]}
        assert client.generate_response("Hi", "Speak Malayalam") == "നമസ്കാരം"
        assert post.call_args.args[0] == (
            f"https://api.cloudflare.com/client/v4/accounts/{'a' * 32}/ai/v1/chat/completions"
        )
        assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer test-token"
        assert post.call_args.kwargs["json"]["messages"][0]["role"] == "system"


@pytest.mark.parametrize("status", [401, 429, 503, 200])
def test_no_provider_switch_on_error(client, status, caplog):
    with patch("app.agents.llm_client.httpx.post") as post:
        post.return_value = httpx.Response(status, request=httpx.Request("POST", "https://example.org"),
                                           json={"choices": []})
        assert client.generate_response("private question") == client.FALLBACK_RESPONSE
        post.assert_called_once()
        assert "test-token" not in caplog.text
        assert "private question" not in caplog.text


def test_missing_token_does_not_make_request(client, monkeypatch):
    monkeypatch.setattr(settings, "CLOUDFLARE_API_TOKEN", "")
    with patch("app.agents.llm_client.httpx.post") as post:
        assert client.generate_response("Hello") == client.FALLBACK_RESPONSE
        post.assert_not_called()


def test_retired_cloudflare_model_is_migrated_before_request(client, monkeypatch):
    monkeypatch.setattr(settings, "CLOUDFLARE_MODEL", "@cf/meta/llama-3.1-8b-instruct")
    with patch("app.agents.llm_client.httpx.post") as post:
        post.return_value.json.return_value = {
            "choices": [{"message": {"content": "Short answer"}}]
        }
        assert client.generate_response("Hello") == "Short answer"
        payload = post.call_args.kwargs["json"]
        assert payload["model"] == "@cf/google/gemma-4-26b-a4b-it"
