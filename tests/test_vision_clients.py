import base64
import io

from PIL import Image

from shorts import llm


def _clear(monkeypatch):
    monkeypatch.setattr(llm, "nvidia_vision_models", lambda k: list(llm.NVIDIA_VISION_MODELS))
    for k in ("GEMINI_API_KEY", "NVIDIA_API_KEY", "LLM_BASE_URL", "LLM_API_KEY", "VISION_PROVIDERS",
              "NVIDIA_VISION_MODEL", "GEMINI_MODEL"):
        monkeypatch.delenv(k, raising=False)


def test_nvidia_first_then_gemini(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("NVIDIA_API_KEY", "x")
    monkeypatch.setenv("GEMINI_API_KEY", "y")
    cs = llm.vision_clients()
    assert cs[-1].name == "gemini" and all(c.name == "nvidia" for c in cs[:-1])
    assert cs[0].model == llm.NVIDIA_VISION_MODELS[0]
    assert all(c._switched and c.max_image_bytes for c in cs if c.name == "nvidia")


def test_order_and_extra_model(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("NVIDIA_API_KEY", "x")
    monkeypatch.setenv("GEMINI_API_KEY", "y")
    monkeypatch.setenv("VISION_PROVIDERS", "gemini,nvidia")
    monkeypatch.setenv("NVIDIA_VISION_MODEL", "qwen/some-vl")
    cs = llm.vision_clients()
    assert cs[0].name == "gemini" and cs[1].model == "qwen/some-vl"


def test_no_keys(monkeypatch):
    _clear(monkeypatch)
    assert llm.vision_clients() == []


def test_fit_images_shrinks():
    im = Image.effect_noise((1600, 1600), 100).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    big = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    content = [{"type": "text", "text": "t"}, {"type": "image_url", "image_url": {"url": big}}]
    out = llm.fit_images(content, 150_000)
    assert out[0] == content[0]
    raw = base64.b64decode(out[1]["image_url"]["url"].split(",", 1)[1])
    assert len(raw) <= 150_000


def test_pick_vision_ids():
    ids = ["meta/llama-3.3-70b-instruct", "nvidia/nv-embedqa-e5-v5", "nvidia/nemotron-nano-12b-v2-vl",
           "qwen/qwen3-vl-235b-a22b-instruct", "google/gemma-4-31b-it", "nvidia/llama-3.1-nemoguard-8b-content-safety",
           "mistralai/mistral-large-3-675b-instruct-2512", "nvidia/nemoretriever-parse"]
    got = llm.pick_vision_ids(ids)
    assert got[0] == "mistralai/mistral-large-3-675b-instruct-2512"
    assert "qwen/qwen3-vl-235b-a22b-instruct" in got and "google/gemma-4-31b-it" in got
    assert got.index("qwen/qwen3-vl-235b-a22b-instruct") < got.index("google/gemma-4-31b-it")
    assert not any(x in got for x in ("meta/llama-3.3-70b-instruct", "nvidia/nv-embedqa-e5-v5",
                                       "nvidia/nemoretriever-parse"))


def test_gone_model_skipped(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("NVIDIA_API_KEY", "x")
    monkeypatch.setattr(llm, "nvidia_vision_models", lambda k: ["a/one-vl", "b/two-vl"])

    class R:
        status_code = 410
        text = "gone"

    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: R())
    monkeypatch.setattr(llm, "_EXHAUSTED", set())
    c = llm.vision_clients()[0]
    try:
        c.chat("s", [{"type": "text", "text": "t"}])
    except llm.LLMUnavailable as exc:
        assert "410" in str(exc)
    assert [x.model for x in llm.vision_clients()] == ["b/two-vl"]
