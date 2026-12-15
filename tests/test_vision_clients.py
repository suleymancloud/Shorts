import base64
import io

from PIL import Image

from shorts import llm


def _clear(monkeypatch):
    for k in ("GEMINI_API_KEY", "NVIDIA_API_KEY", "LLM_BASE_URL", "LLM_API_KEY", "VISION_PROVIDERS",
              "NVIDIA_VISION_MODEL", "GEMINI_MODEL"):
        monkeypatch.delenv(k, raising=False)


def test_nvidia_first_then_gemini(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("NVIDIA_API_KEY", "x")
    monkeypatch.setenv("GEMINI_API_KEY", "y")
    cs = llm.vision_clients()
    assert [c.name for c in cs] == ["nvidia"] * len(llm.NVIDIA_VISION_MODELS) + ["gemini"]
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
