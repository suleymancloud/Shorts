from shorts.llm import choose_model


def test_choose_model_picks_newest_stable_flash():
    ids = ["gemini-2.5-flash-lite", "gemini-3.0-flash", "gemini-3.1-flash-preview", "gemini-3.0-pro",
           "text-embedding-004", "gemini-3.0-flash-image"]
    assert choose_model("gemini-2.5-flash", ids) == "gemini-3.0-flash"


def test_choose_model_none_when_empty():
    assert choose_model("gemini-2.5-flash", ["text-embedding-004"]) is None


def test_fallback_models_after_quota():
    from shorts.llm import fallback_models
    ids = ["gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.8-flash-lite", "gemini-3.8-pro",
           "gemini-3.9-flash-preview", "text-embedding-004", "gemini-3.8-flash-image"]
    order = fallback_models("gemini-3.8-flash", ids, {"gemini-3.8-flash"})
    assert order == ["gemini-3.5-flash", "gemini-3.8-flash-lite"]
    assert fallback_models("gemini-3.8-flash", ids, {"gemini-3.5-flash", "gemini-3.8-flash-lite"}) == []


def test_fallback_ends_with_gemma_and_skips_tried():
    from shorts.llm import _messages, fallback_models
    ids = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.7-flash-lite", "gemma-3-27b-it", "gemma-3-4b-it",
           "gemma-3n-e4b-it", "gemma-3-12b-it"]
    out = fallback_models("gemini-3.8-flash", ids, {"gemini-3.7-flash"})
    assert out == ["gemini-3.7-flash-lite", "gemma-3-27b-it", "gemma-3-12b-it"]
    msgs = _messages("gemma-3-27b-it", "SYS", [{"type": "text", "text": "u"}])
    assert len(msgs) == 1 and msgs[0]["content"][0]["text"] == "SYS"
    assert _messages("gemini-3.8-flash", "SYS", "u")[0]["role"] == "system"
