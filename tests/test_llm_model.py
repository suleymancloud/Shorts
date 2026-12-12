from shorts.llm import choose_model


def test_choose_model_picks_newest_stable_flash():
    ids = ["gemini-2.5-flash-lite", "gemini-3.0-flash", "gemini-3.1-flash-preview", "gemini-3.0-pro",
           "text-embedding-004", "gemini-3.0-flash-image"]
    assert choose_model("gemini-2.5-flash", ids) == "gemini-3.0-flash"


def test_choose_model_none_when_empty():
    assert choose_model("gemini-2.5-flash", ["text-embedding-004"]) is None
