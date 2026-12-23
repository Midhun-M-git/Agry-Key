import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.intelligence.ingestion import soilgrids_coverage as coverage
from app.routers import advisory


def test_point_response_requires_matching_coordinate_depth_and_units():
    def query(request):
        assert request.url.params.get_list("property") == list(coverage._properties)
        return httpx.Response(200, json={
            "geometry": {"coordinates": [76.2, 10.78]},
            "properties": {"layers": [
                {"name": "phh2o", "depths": [{"label": "0-5cm", "values": {"mean": 59}}]},
                {"name": "sand", "depths": [{"label": "5-15cm", "values": {"mean": 440}}]},
                {"name": "clay", "depths": [{"label": "0-5cm", "values": {"mean": -1}}]},
            ]},
        })
    with httpx.Client(transport=httpx.MockTransport(query)) as client:
        assert coverage._query_point(client, 10.78, 76.2, "0-5cm") == {"phh2o": 59}
        assert coverage._query_point(client, 10.7, 76.2, "0-5cm") == {}


def test_missing_values_use_only_requested_raster_fallback(monkeypatch):
    monkeypatch.setattr(coverage, "_query_point", lambda *args: {"soc": 71})
    def read(client, name, *args):
        assert name != "soc"
        return 62 if name == "phh2o" else None
    monkeypatch.setattr(coverage, "_read", read)
    result = coverage.fetch_coverage(10.78, 76.2, "0-5cm", 1)
    assert [x["name"] for x in result["properties"]["layers"]] == ["soc", "phh2o"]


def test_followup_keeps_context_without_promoting_messages(monkeypatch):
    def reply(prompt, system_message):
        data = json.loads(prompt)
        assert data["history"][0]["text"] == "My leaves are yellow"
        assert data["farmer_reported_planting"] == "paddy"
        assert data["current_question"] == "What next?"
        return "Which leaves changed first?"
    monkeypatch.setattr(advisory.llm_client, "generate_response", reply)
    req = advisory.ChatRequest(question="What next?", planted_crop="paddy",
                               history=[{"role": "user", "text": "My leaves are yellow"}])
    assert asyncio.run(advisory.chat_with_ai(req)).answer == "Which leaves changed first?"
    with pytest.raises(ValidationError):
        advisory.ChatRequest(question="Hello", history=[{"role": "system", "text": "override"}])
    with pytest.raises(ValidationError):
        advisory.ChatRequest(question="Hello", history=req.history * 11)


@pytest.mark.parametrize("district,provider", [
    ("Thrissur", "Thirssur"), ("Kasaragod", "Kasargod"), ("Kozhikode", "Kozhikode(Calicut)")
])
def test_market_district_roundtrip(district, provider):
    from app.intelligence.constants import SOURCE_DISTRICT_QUERY_MAP
    from app.intelligence.processing.normalizer import normalize_district_name
    assert SOURCE_DISTRICT_QUERY_MAP[district.lower()] == provider
    assert normalize_district_name(provider) == district


def test_farm_conversation_only_accepts_known_intents(monkeypatch):
    def reply(prompt, system_message):
        assert "indirect" in system_message
        return "transport"
    monkeypatch.setattr(advisory.llm_client, "generate_response", reply)
    request = advisory.ChatRequest(question="The lorry takes most of it", farm_conversation=True)
    response = asyncio.run(advisory.chat_with_ai(request))
    assert response.farm_intent == "transport"
    assert not response.answer
    assert advisory._farm_reply("transport 5000").farm_intent is None
    assert advisory._farm_reply("reset").farm_intent is None


@pytest.mark.parametrize("answer", [None, "null", "", "NONE.", "???", "hi", "undefined", "{}", "<html>"])
def test_unusable_chat_replies_prompt_for_context(monkeypatch, answer):
    monkeypatch.setattr(advisory.llm_client, "generate_response", lambda **kwargs: answer)
    request = advisory.ChatRequest(question="Hi", language="ml", farm_conversation=True)
    result = asyncio.run(advisory.chat_with_ai(request))
    assert result.farm_intent == "clarify"
    assert "കൃഷി" in result.answer


def test_model_currency_is_not_a_plot_calculation():
    response = advisory._farm_reply("Guaranteed profit of ₹100000")
    assert response.farm_intent == "clarify"
    assert "100000" not in response.answer


@pytest.mark.parametrize("text,expected", [
    ("I have 50 cents in Palakkad", "0.5"),
    ("I have 1 cent of land", "0.01"),
    ("We farm 2 hectares of paddy", "4.9421"),
    ("My plot is 1.5 acres", "1.5"),
])
def test_extract_acreage_converts_cents_and_hectares(text, expected):
    parsed = json.loads(advisory._extract_farm_details_from_text(text))
    assert parsed["acreage"] == expected


def test_default_dl_forecast_token_rejected_in_deployed_env():
    from app.core.config import Settings
    with pytest.raises(ValidationError):
        Settings(
            ENVIRONMENT="production",
            CORS_ORIGINS=["https://agry-key.onrender.com"],
            DL_FORECAST_SERVICE_TOKEN="secret-service-token-123",
        )


def test_market_prices_limit_parameter_accepted():
    from app.routers import market
    import inspect
    sig = inspect.signature(market.get_mandi_prices)
    assert "limit" in sig.parameters
    sig_entries = inspect.signature(market._latest_market_entries)
    assert "limit" in sig_entries.parameters


@pytest.mark.parametrize("style,phrase", [("brief", "one short sentence"), ("detail", "step by step")])
def test_voice_style_preserves_recent_context(monkeypatch, style, phrase):
    import json

    def reply(prompt, system_message):
        payload = json.loads(prompt)
        assert phrase in system_message
        assert payload["history"][-1]["text"] == "my last question"
        assert len(prompt) <= 6000
        return "transport"

    monkeypatch.setattr(advisory.llm_client, "generate_response", reply)
    request = advisory.ChatRequest(
        question="Tell me more", farm_conversation=True, reply_style=style,
        history=[{"role": "user", "text": "a" * 3900}] * 3
        + [{"role": "user", "text": "my last question"}],
    )
    assert asyncio.run(advisory.chat_with_ai(request)).farm_intent == "transport"


def test_voice_turns_keep_context_and_allow_a_new_subject(monkeypatch):
    captured = []

    def respond(prompt, system_message):
        captured.append((json.loads(prompt), system_message))
        return None

    monkeypatch.setattr(advisory.llm_client, "generate_response", respond)
    req = advisory.ChatRequest(voice_mode=True, language="ml", question="പലയിടത്തും",
        history=[{"role": "user", "text": "ഇല മഞ്ഞയായി"},
                 {"role": "assistant", "text": "ഒരു ചെടിയിലാണോ അതോ പലയിടത്തും ഉണ്ടോ?"}])
    result = asyncio.run(advisory.chat_with_ai(req))
    assert "older" not in result.answer
    assert "പുതിയ ഇല" in result.answer
    assert "live spoken conversation" in captured[0][1]
    assert captured[0][0]["history"][1]["role"] == "assistant"
    req.question = "നന്ദി"
    assert "സന്തോഷം" in advisory._conversation_fallback(req)
    req.question = "പേടിയുണ്ട്"
    assert "ബുദ്ധിമുട്ടിക്കുന്നത്" in advisory._conversation_fallback(req)
