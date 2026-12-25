"""OpenAI uyumlu sohbet API istemcisi.

Ücretsiz katmanı olan sağlayıcılar (hepsi OpenAI uyumlu uç nokta sunar):
  gemini  -> Google AI Studio anahtarı (GEMINI_API_KEY)
  nvidia  -> NVIDIA NIM / build.nvidia.com anahtarı (NVIDIA_API_KEY)
  groq    -> Groq anahtarı (GROQ_API_KEY)
  custom  -> LLM_BASE_URL + LLM_API_KEY + LLM_MODEL

LLM_PROVIDER verilmezse anahtarı bulunan ilk sağlayıcı kullanılır.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass

import requests

from .config import env

log = logging.getLogger(__name__)
_CHOSEN: dict = {}  # (base_url, istenen model) -> bu süreçte seçilen güncel model
_EXHAUSTED: set = set()  # bu süreçte ücretsiz kotası biten modeller

PRESETS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "gemini-2.5-flash"),
    "nvidia": ("https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY", "meta/llama-3.3-70b-instruct"),
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "llama-3.3-70b-versatile"),
}


# Görsel inceleme modelleri (OpenAI uyumlu, image_url kabul eder). NVIDIA'da sıradaki model
# bir öncekine erişilemezse denenir. NVIDIA_VISION_MODEL ile başa başka model eklenebilir.
NVIDIA_VISION_MODELS = (
    "mistralai/mistral-large-3-675b-instruct-2512",
    "meta/llama-4-maverick-17b-128e-instruct",
    "nvidia/nemotron-nano-12b-v2-vl",
)
NVIDIA_MAX_IMAGE_BYTES = 180_000  # barındırılan uçta satır içi (base64) görsel için güvenli üst sınır


class LLMUnavailable(RuntimeError):
    pass


@dataclass
class LLMClient:
    name: str
    base_url: str
    api_key: str
    model: str
    timeout: int = 180
    _switched: bool = False
    max_image_bytes: int | None = None

    def chat(self, system: str, user: str | list, *, temperature: float = 0.9, retries: int = 3) -> str:
        """`user` düz metin ya da OpenAI biçiminde içerik listesi (metin + image_url) olabilir."""
        url = self.base_url.rstrip("/") + "/chat/completions"
        for _ in range(10):  # zincirin sonundaki modele git
            cached = _CHOSEN.get((self.base_url, self.model))
            if not cached or cached == self.model:
                break
            self.model, self._switched = cached, True
        if self.max_image_bytes and isinstance(user, list):
            user = fit_images(user, self.max_image_bytes)
        payload = {"model": self.model, "temperature": temperature, "messages": _messages(self.model, system, user)}
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        last: Exception | None = None
        attempt = switches = 0
        while attempt < retries:
            if switches > 8:
                break
            try:
                if self.base_url in _PROVIDER_DOWN:
                    raise LLMUnavailable(f"{self.name} bu çalışmada kapalı: {_PROVIDER_DOWN[self.base_url]}")
                r = requests.post(url, json=payload, headers=headers, timeout=self.timeout)
                if r.status_code == 503 and "content safety screening" in r.text.lower():
                    # NVIDIA'nın güvenlik taraması kapalıyken hiçbir model cevap vermiyor: bu çalışmada NVIDIA'yı atla
                    _PROVIDER_DOWN[self.base_url] = r.text[:120]
                    raise LLMUnavailable(f"{self.name} HTTP 503: {r.text[:200]}")
                if r.status_code == 404 and not self._switched:
                    # Model emekliye ayrılmış olabilir: sağlayıcının listesinden güncel olanı seç
                    newer = self.pick_model()
                    if newer and newer != self.model:
                        log.warning("%s: %s modeli bulunamadı, %s kullanılıyor", self.name, self.model, newer)
                        _CHOSEN[(self.base_url, self.model)] = newer
                        self.model = payload["model"] = newer
                        self._switched = True
                        r = requests.post(url, json=payload, headers=headers, timeout=self.timeout)
                if r.status_code in (404, 410) and self.max_image_bytes:
                    # Görsel model bu uçta yok ya da emekli: tekrar denemeden sıradakine geçilsin
                    _EXHAUSTED.add(self.model)
                    raise LLMUnavailable(f"{self.name} {self.model} HTTP {r.status_code}: {r.text[:300]}")
                if r.status_code == 404 and self._switched:
                    # Listede görünen ama bu anahtarla çağrılamayan model: sıradakine geç
                    _EXHAUSTED.add(self.model)
                    nxt = self.next_free_model()
                    if nxt:
                        log.warning("%s: %s bu anahtarla açılmıyor, %s deneniyor", self.name, self.model, nxt)
                        _CHOSEN[(self.base_url, self.model)] = nxt
                        self.model = payload["model"] = nxt
                        payload["messages"] = _messages(nxt, system, user)
                        switches += 1
                        continue
                if r.status_code == 429 and "quota" in r.text.lower():
                    # Ücretsiz kota modele göre ayrı: bu modelin kotası bittiyse sıradaki ücretsiz modele geç
                    _EXHAUSTED.add(self.model)
                    nxt = self.next_free_model()
                    if nxt:
                        log.warning("%s: %s kotası bitti, %s deneniyor", self.name, self.model, nxt)
                        _CHOSEN[(self.base_url, self.model)] = nxt
                        self.model = payload["model"] = nxt
                        payload["messages"] = _messages(nxt, system, user)
                        switches += 1
                        continue
                if (r.status_code == 503 and "generativelanguage" in self.base_url
                        and ("demand" in r.text.lower() or "unavailable" in r.text.lower())):
                    # Gemini'de bu model aşırı yoğun: aynı modeli beklemek yerine sıradaki ücretsiz modele geç
                    _EXHAUSTED.add(self.model)
                    nxt = self.next_free_model()
                    if nxt:
                        log.warning("%s: %s çok yoğun (503), %s deneniyor", self.name, self.model, nxt)
                        _CHOSEN[(self.base_url, self.model)] = nxt
                        self.model = payload["model"] = nxt
                        payload["messages"] = _messages(nxt, system, user)
                        switches += 1
                        continue
                if r.status_code in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"{self.name} HTTP {r.status_code}: {r.text[:200]}")
                r.raise_for_status()
                return r.json()["choices"][0]["message"].get("content") or ""
            except LLMUnavailable:
                raise
            except Exception as exc:  # noqa: BLE001
                last = exc
                log.warning("%s deneme %d başarısız: %s", self.name, attempt + 1, str(exc)[:200])
                if isinstance(exc, requests.Timeout) and "generativelanguage" in self.base_url:
                    # Gemini'de bu model cevap vermiyor: sıradaki ücretsiz modele geç
                    _EXHAUSTED.add(self.model)
                    nxt = self.next_free_model()
                    if nxt:
                        log.warning("%s: %s zaman aşımı, %s deneniyor", self.name, self.model, nxt)
                        _CHOSEN[(self.base_url, self.model)] = nxt
                        self.model = payload["model"] = nxt
                        payload["messages"] = _messages(nxt, system, user)
                        switches += 1
                        continue
                time.sleep(min(60, 8 * (attempt + 1)) if "429" in str(exc) else 2 * (attempt + 1))
                attempt += 1
        raise LLMUnavailable(f"{self.name} cevap vermedi: {last}")

    def next_free_model(self) -> str | None:
        options = fallback_models(self.model, self._model_ids(), _EXHAUSTED)
        return options[0] if options else None

    def _model_ids(self) -> list[str]:
        try:
            r = requests.get(self.base_url.rstrip("/") + "/models",
                             headers={"Authorization": f"Bearer {self.api_key}"}, timeout=30)
            r.raise_for_status()
            return [str(m.get("id", "")).removeprefix("models/") for m in r.json().get("data", [])]
        except Exception as exc:  # noqa: BLE001
            log.warning("%s model listesi alınamadı: %s", self.name, exc)
            return []

    def pick_model(self) -> str | None:
        """Sağlayıcının model listesinden ayarlı modele en yakın güncel sohbet modelini seçer."""
        try:
            r = requests.get(self.base_url.rstrip("/") + "/models",
                             headers={"Authorization": f"Bearer {self.api_key}"}, timeout=30)
            r.raise_for_status()
            ids = [str(m.get("id", "")).removeprefix("models/") for m in r.json().get("data", [])]
        except Exception as exc:  # noqa: BLE001
            log.warning("%s model listesi alınamadı: %s", self.name, exc)
            return None
        return choose_model(self.model, ids)


_PROVIDER_DOWN: dict[str, str] = {}


def _messages(model: str, system: str, user: str | list) -> list[dict]:
    """Gemma sistem mesajı kabul etmiyor: sistem metni kullanıcı mesajının başına eklenir."""
    if "gemma" not in model:
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]
    if isinstance(user, list):
        return [{"role": "user", "content": [{"type": "text", "text": system}, *user]}]
    return [{"role": "user", "content": f"{system}\n\n{user}"}]


_SKIP = ("embed", "image", "tts", "audio", "live", "vision", "lite", "nano", "guard", "aqa", "learnlm", "gemma")


def _version(model_id: str) -> tuple:
    return tuple(int(n) for n in re.findall(r"\d+", model_id)[:3])


def choose_model(wanted: str, ids: list[str]) -> str | None:
    """`wanted` ailesinden (ör. flash) en yeni kararlı sohbet modelini seçer."""
    family = next((f for f in ("flash", "pro", "70b", "8b") if f in wanted), "")
    cands = [i for i in ids if i and not any(s in i for s in _SKIP) and (not family or family in i)]
    if not cands:
        return None
    stable = [i for i in cands if "preview" not in i and "exp" not in i] or cands
    return max(stable, key=lambda i: (_version(i), -len(i)))


def fallback_models(current: str, ids: list[str], tried: set) -> list[str]:
    """Kotası biten modelden sonra denenecek modeller: aynı ailenin kararlı sürümleri (yeniden eskiye),
    sonra aynı ailenin lite sürümleri."""
    family = next((f for f in ("flash", "pro") if f in current), "flash")
    skip = tuple(s for s in _SKIP if s != "lite")
    cands = [i for i in ids if i and family in i and not any(s in i for s in skip)
             and "preview" not in i and "exp" not in i and i not in tried and i != current]
    cands = sorted(cands, key=lambda i: ("lite" in i, tuple(-n for n in _version(i)), len(i)))
    # Son çare: görsel destekleyen açık Gemma modelleri (ayrı ücretsiz kota), büyükten küçüğe
    gemma = [i for i in ids if re.fullmatch(r"gemma-\d+-\d+b-it", i) and int(re.findall(r"(\d+)b", i)[0]) >= 12
             and i not in tried and i != current]
    return cands + sorted(gemma, key=lambda i: tuple(-n for n in _version(i)))


def available_clients() -> list[LLMClient]:
    """Anahtarı tanımlı sağlayıcıları tercih sırasıyla döndürür."""
    clients: list[LLMClient] = []
    custom_url = env("LLM_BASE_URL")
    if custom_url and env("LLM_API_KEY"):
        clients.append(LLMClient("custom", custom_url, env("LLM_API_KEY") or "", env("LLM_MODEL", "gpt-4o-mini") or ""))
    order = [p for p in (env("LLM_PROVIDER") or "").split(",") if p] or list(PRESETS)
    for name in order:
        if name not in PRESETS:
            continue
        base, key_env, model = PRESETS[name]
        key = env(key_env)
        if key:
            model = env(f"{name.upper()}_MODEL", model) or model
            clients.append(LLMClient(name, base, key, model))
    return clients


def vision_clients() -> list[LLMClient]:
    """Görsel inceleme yapabilen istemciler, tercih sırasıyla.

    Varsayılan sıra: nvidia (NVIDIA_API_KEY), gemini (GEMINI_API_KEY), custom (LLM_BASE_URL).
    VISION_PROVIDERS=gemini,nvidia gibi bir değerle sıra değiştirilebilir. Her NVIDIA modeli ayrı
    istemcidir: biri açılmazsa ya da cevap vermezse sıradaki denenir. Model listesi değiştirilmez
    (metin modeline düşülmez), çünkü görsel istekte metin modeli işe yaramaz.
    """
    order = [p.strip() for p in (env("VISION_PROVIDERS") or "nvidia,gemini,custom").split(",") if p.strip()]
    clients: list[LLMClient] = []
    for name in order:
        if name == "nvidia" and env("NVIDIA_API_KEY"):
            models = [m.strip() for m in (env("NVIDIA_VISION_MODEL") or "").split(",") if m.strip()]
            for m in dict.fromkeys([*models, *nvidia_vision_models(env("NVIDIA_API_KEY") or "")]):
                if m in _EXHAUSTED:
                    continue
                clients.append(LLMClient("nvidia", PRESETS["nvidia"][0], env("NVIDIA_API_KEY") or "", m,
                                         _switched=True, max_image_bytes=NVIDIA_MAX_IMAGE_BYTES))
        elif name == "gemini" and env("GEMINI_API_KEY"):
            base, key_env, model = PRESETS["gemini"]
            clients.append(LLMClient("gemini", base, env(key_env) or "", env("GEMINI_MODEL", model) or model))
        elif name == "custom" and env("LLM_BASE_URL") and env("LLM_API_KEY"):
            clients.append(LLMClient("custom", env("LLM_BASE_URL") or "", env("LLM_API_KEY") or "",
                                     env("LLM_MODEL", "gpt-4o-mini") or ""))
    return clients


_VL_RE = re.compile(r"(?:^|[-/_.])(?:vl|vlm|vision|omni|multimodal|maverick|scout|pixtral)(?:$|[-/_.\d])|"
                    r"mistral-(?:large|medium|small)-3|ministral-3|gemma-[34]|qwen\d(?:\.\d)?-vl|kimi-k2\.5|"
                    r"cosmos-reason", re.I)
_VL_SKIP = re.compile(r"embed|rerank|guard|safety|parse|ocr|retriever|clip|siglip|tts|asr|audio|reward|nv-dinov|"
                      r"grounding|segment|detector|paddle|deplot|kosmos|neva-22b|fuyu", re.I)
_VL_LIST: dict = {}


def pick_vision_ids(ids: list[str]) -> list[str]:
    """NVIDIA katalog listesinden görsel girdi alması muhtemel sohbet modellerini sırala:
    önce bilinen iyi modeller (bulunanlar), sonra adı görsel modele benzeyenler, büyükten küçüğe."""
    known = [m for m in NVIDIA_VISION_MODELS if m in ids]
    rest = [i for i in ids if i not in known and _VL_RE.search(i) and not _VL_SKIP.search(i)]

    def size(i: str) -> float:
        m = re.findall(r"(\d+(?:\.\d+)?)b(?![a-z])", i.lower())
        return float(m[0]) if m else 0.0

    rest.sort(key=lambda i: (-size(i), i))
    return known + rest


def nvidia_vision_models(api_key: str) -> list[str]:
    """Anahtarla erişilebilen NVIDIA modellerinden görsel olanlar; liste alınamazsa sabit liste."""
    if "ids" not in _VL_LIST:
        ids: list[str] = []
        try:
            r = requests.get(PRESETS["nvidia"][0] + "/models", headers={"Authorization": f"Bearer {api_key}"},
                             timeout=30)
            r.raise_for_status()
            ids = [str(m.get("id", "")) for m in r.json().get("data", [])]
        except Exception as exc:  # noqa: BLE001
            log.warning("nvidia model listesi alınamadı: %s", exc)
        _VL_LIST["ids"] = pick_vision_ids(ids) if ids else list(NVIDIA_VISION_MODELS)
        log.info("nvidia görsel model adayları: %s", ", ".join(_VL_LIST["ids"][:12]))
    return list(_VL_LIST["ids"])


def fit_images(content: list, max_bytes: int) -> list:
    """Satır içi JPEG görselleri `max_bytes` altına indirir (önce kalite, sonra boyut)."""
    import base64
    import io

    from PIL import Image

    out = []
    for part in content:
        url = ((part or {}).get("image_url") or {}).get("url", "") if isinstance(part, dict) else ""
        if not url.startswith("data:image/") or ";base64," not in url:
            out.append(part)
            continue
        raw = base64.b64decode(url.split(";base64,", 1)[1])
        if len(raw) <= max_bytes:
            out.append(part)
            continue
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        data = raw
        for _ in range(8):
            for q in (80, 70, 60):
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=q)
                data = buf.getvalue()
                if len(data) <= max_bytes:
                    break
            if len(data) <= max_bytes:
                break
            im = im.resize((max(32, int(im.width * 0.8)), max(32, int(im.height * 0.8))))
        out.append({"type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(data).decode()}})
    return out


def vision_check(limit: int = 12) -> list[tuple[str, str, str]]:
    """Görsel istemcileri küçük bir test görseliyle dener: (sağlayıcı, model, sonuç). Anahtar yazdırılmaz."""
    import base64
    import io

    from PIL import Image, ImageDraw, ImageFont

    im = Image.new("RGB", (320, 160), "white")
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 72)
    except OSError:
        font = ImageFont.load_default()
    d.text((60, 40), "47", fill="black", font=font)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    content = [{"type": "text", "text": "What number is written in the image? Answer with digits only."},
               {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()}}]
    out = []
    for c in vision_clients()[:limit]:
        try:
            ans = (c.chat("You read images.", content, temperature=0.0, retries=1) or "").strip()
            out.append((c.name, c.model, "çalışıyor" if "47" in ans else f"cevap yanlış: {ans[:40]!r}"))
        except Exception as exc:  # noqa: BLE001
            out.append((c.name, c.model, f"hata: {str(exc)[:160]}"))
    return out
