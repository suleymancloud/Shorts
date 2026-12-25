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


def test_gemini_overloaded_model_switches_to_next(monkeypatch):
    from shorts import llm

    class R:
        def __init__(self, code, text="", data=None):
            self.status_code, self.text, self._d = code, text, data

        def json(self):
            return self._d

        def raise_for_status(self):
            pass

    calls = []

    def post(url, json, headers, timeout):
        calls.append(json["model"])
        if json["model"] == "gemini-3.8-flash":
            return R(503, '{"error":{"message":"This model is currently experiencing high demand","status":"UNAVAILABLE"}}')
        return R(200, data={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(llm.requests, "post", post)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm.LLMClient, "_model_ids", lambda self: ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.8-flash-lite"])
    llm._EXHAUSTED.clear()
    c = llm.LLMClient("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "k", "gemini-3.8-flash")
    c._switched = True
    assert c.chat("s", "u") == "ok"
    assert calls == ["gemini-3.8-flash", "gemini-3.7-flash"]
    llm._EXHAUSTED.clear()


def test_gemini_timeout_switches_to_next(monkeypatch):
    from shorts import llm

    class R:
        status_code, text = 200, ""

        def json(self):
            return {"choices": [{"message": {"content": "ok"}}]}

        def raise_for_status(self):
            pass

    calls = []

    def post(url, json, headers, timeout):
        calls.append(json["model"])
        if json["model"] == "gemini-3.8-flash":
            raise llm.requests.ReadTimeout("Read timed out")
        return R()

    monkeypatch.setattr(llm.requests, "post", post)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm.LLMClient, "_model_ids", lambda self: ["gemini-3.8-flash", "gemini-3.7-flash"])
    llm._EXHAUSTED.clear(); llm._CHOSEN.clear()
    c = llm.LLMClient("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "k", "gemini-3.8-flash")
    c._switched = True
    assert c.chat("s", "u") == "ok"
    assert calls == ["gemini-3.8-flash", "gemini-3.7-flash"]
    llm._EXHAUSTED.clear(); llm._CHOSEN.clear()


def test_nvidia_safety_outage_skips_provider(monkeypatch):
    from shorts import llm

    class R:
        status_code, text = 503, '{"error":{"message":"content safety screening is temporarily unavailable"}}'

    calls = []

    def post(url, json, headers, timeout):
        calls.append(json["model"])
        return R()

    monkeypatch.setattr(llm.requests, "post", post)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    llm._PROVIDER_DOWN.clear()
    base = "https://integrate.api.nvidia.com/v1"
    a = llm.LLMClient("nvidia", base, "k", "m1")
    b = llm.LLMClient("nvidia", base, "k", "m2")
    import pytest
    with pytest.raises(llm.LLMUnavailable):
        a.chat("s", "u")
    with pytest.raises(llm.LLMUnavailable):
        b.chat("s", "u")
    assert calls == ["m1"]
    llm._PROVIDER_DOWN.clear()


def test_model_switches_do_not_use_up_retries(monkeypatch):
    from shorts import llm

    class R:
        def __init__(self, code, text="", data=None):
            self.status_code, self.text, self._d = code, text, data

        def json(self):
            return self._d

        def raise_for_status(self):
            pass

    busy = {"gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-flash-latest"}
    calls = []

    def post(url, json, headers, timeout):
        calls.append(json["model"])
        if json["model"] in busy:
            return R(503, '{"error":{"message":"high demand","status":"UNAVAILABLE"}}')
        return R(200, data={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(llm.requests, "post", post)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm.LLMClient, "_model_ids", lambda self: [*busy, "gemini-3.5-flash"])
    llm._EXHAUSTED.clear(); llm._CHOSEN.clear(); llm._PROVIDER_DOWN.clear()
    c = llm.LLMClient("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "k", "gemini-3.8-flash")
    c._switched = True
    assert c.chat("s", "u") == "ok"
    assert calls[-1] == "gemini-3.5-flash"
    llm._EXHAUSTED.clear(); llm._CHOSEN.clear()
