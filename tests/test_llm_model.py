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
