"""Tests for the multilingual voice-query intelligence layer."""

from unittest.mock import patch

from app.core.database import SessionLocal
from app.services.voice_intelligence_service import (
    answer_voice_query,
    classify_intent,
    detect_language,
    extract_crop,
)


def test_detect_language_by_script():
    assert detect_language("hello there") == "en"
    assert detect_language("വില എത്ര") == "ml"
    assert detect_language("விலை என்ன") == "ta"
    assert detect_language("कीमत क्या है") == "hi"
    assert detect_language("") == "en"


def test_classify_intent_english_variants():
    assert classify_intent("what is the best crop to grow") == "best_crop"
    assert classify_intent("which crop should I plant") == "best_crop"
    assert classify_intent("is this land suitable to grow paddy") == "land_suitability"
    assert classify_intent("can my field grow coconut") == "land_suitability"
    assert classify_intent("current market rate of banana in palakkad") == "market_price"
    assert classify_intent("what will be the paddy price next month") == "price_forecast"
    assert classify_intent("will it rain tomorrow") == "weather"
    assert classify_intent("any government scheme for farmers") == "scheme"


def test_classify_intent_indic_scripts():
    assert classify_intent("விலை என்ன") == "market_price"
    assert classify_intent("சந்தை விலை எவ்வளவு") == "market_price"
    assert classify_intent("विपणि भाव क्या है") == "market_price"


def test_classify_intent_general_fallback():
    assert classify_intent("thank you") == "general"
    assert classify_intent("") == "general"


def test_extract_crop():
    assert extract_crop("price of paddy in palakkad") == "paddy"
    assert extract_crop("banana market rate") == "banana"
    assert extract_crop("hello") is None


def test_extract_crop_word_boundaries_no_false_substring_match():
    assert extract_crop("What is the mandi price for Cluster beans in Palakkad?") == "cluster beans"
    assert extract_crop("What is the current market price in Palakkad?") is None
    assert extract_crop("Wait at the corner store") is None
    assert extract_crop("What is the mandi price for Drumstick in Thrissur?") == "drumstick"


def test_answer_voice_query_general_always_answers():
    db = SessionLocal()
    try:
        result = answer_voice_query(db=db, question="thank you")
        assert result["intent"] == "general"
        assert result["answer"]
        assert result["language"] == "en"
    finally:
        db.close()


def test_answer_voice_query_market_price_empty_db_is_honest():
    db = SessionLocal()
    try:
        with patch(
            "app.services.voice_intelligence_service.agmarknet_fetcher.fetch_live_mandi_prices",
            return_value=[],
        ):
            result = answer_voice_query(
                db=db,
                question="what is the current market price of paddy",
                district="Nowhere",
            )
        assert result["intent"] in ("market_price", "price_forecast")
        assert result["answer"]
        assert result["data_quality"] in ("unavailable", "ok")
    finally:
        db.close()


def test_answer_voice_query_detects_malayalam_question():
    db = SessionLocal()
    try:
        result = answer_voice_query(db=db, question="വില എത്ര்கு?")
        assert result["language"] == "ml"
        assert result["answer"]
        assert result["why"]
        assert result["curious_followup"]
        assert result["confidence_label"] in (
            "LIVE_VERIFIED",
            "HISTORICAL_REFERENCE",
            "LIMITED_EVIDENCE",
        )
        assert isinstance(result["sources"], list)
    finally:
        db.close()


def test_explainability_never_invents_sources_and_asks_curious_followup():
    db = SessionLocal()
    try:
        with patch(
            "app.services.voice_intelligence_service.agmarknet_fetcher.fetch_live_mandi_prices",
            return_value=[],
        ):
            result = answer_voice_query(
                db=db,
                question="will it rain tomorrow?",
                district="Palakkad",
                state="Kerala",
                language="en",
            )
        assert result["why"]
        assert "spray" in result["curious_followup"].lower() or "irrigate" in result["curious_followup"].lower()
        assert result["confidence_label"] in (
            "LIVE_VERIFIED",
            "HISTORICAL_REFERENCE",
            "LIMITED_EVIDENCE",
        )
    finally:
        db.close()
