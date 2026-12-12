"""Senaryo kaynağı: önce elle hazırlanmış kuyruk, kuyruk boşsa LLM."""

from __future__ import annotations

import logging
import random
from pathlib import Path

import yaml

from .config import Channel
from .llm import LLMClient, LLMUnavailable, available_clients
from .script import ScriptError, VideoScript, from_dict, parse_llm_json, slugify
from .state import History

log = logging.getLogger(__name__)


class NoContent(RuntimeError):
    pass


def queue_files(channel: Channel) -> list[Path]:
    if not channel.queue_path.exists():
        return []
    return sorted(p for p in channel.queue_path.glob("*.y*ml") if p.is_file())


def next_from_queue(channel: Channel, history: History) -> VideoScript | None:
    used = history.used_ids(channel.slug)
    for path in queue_files(channel):
        sid = path.stem
        if sid in used:
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        try:
            return from_dict(data, default_id=sid, source="queue")
        except ScriptError as exc:
            log.warning("Kuyruk dosyası atlandı (%s): %s", path.name, exc)
    return None


SYSTEM_PROMPT = """Sen viral YouTube Shorts senaristisin. Sadece geçerli JSON döndürürsün.
Kurallar:
- Dil: {language}. Doğal, akıcı, konuşma dili; kısa cümleler.
- İlk cümle güçlü bir kanca olsun (soru, şaşırtıcı bilgi ya da merak boşluğu).
- Toplam seslendirme {min_words}-{max_words} kelime (yaklaşık {seconds} saniye).
- 5-8 sahne. Her sahne 1-2 cümle.
- Emin olmadığın bilgiyi yazma. Fiyat, adres, telefon, çalışma saati, tarih ve istatistik VERME.
- Son sahne şu çağrıyla bitsin (anlamını koru): "{cta_spoken}"
- Yasak konular: {banned}
JSON şeması:
{{
  "title": "Merak uyandıran başlık, en fazla 70 karakter, emoji yok",
  "hook": "Ekranın üstünde duracak 2-5 kelimelik kanca",
  "topic": "kısa konu etiketi",
  "description": "2-3 cümlelik açıklama",
  "tags": ["5-10 etiket"],
  "scenes": [
    {{"text": "seslendirme cümlesi",
      "image_query": "yer/nesne adıyla özgül görsel araması (yerel dilde, örn. 'Odunpazarı evleri Eskişehir')",
      "stock_query": "2-4 kelimelik İngilizce stok video araması (örn. 'old wooden houses street')"}}
  ]
}}"""

USER_PROMPT = """Kanal: {name}
Konu alanı: {niche}
Hedef kitle: {audience}
Ton: {tone}
Bu videonun konusu: {topic}
Daha önce yapılan videolar (tekrar etme, farklı açı bul):
{recent}
Şimdi tek bir Shorts senaryosu üret."""


def build_prompts(channel: Channel, topic: str, recent: list[str]) -> tuple[str, str]:
    seconds = channel.target_seconds
    system = SYSTEM_PROMPT.format(
        language=channel.language,
        min_words=int(seconds * 2.0),
        max_words=int(seconds * 2.8),
        seconds=seconds,
        cta_spoken=channel.cta_spoken or channel.cta_text,
        banned=", ".join(channel.banned) or "yok",
    )
    user = USER_PROMPT.format(
        name=channel.name,
        niche=channel.niche,
        audience=channel.audience,
        tone=channel.tone,
        topic=topic,
        recent="\n".join(f"- {t}" for t in recent) or "- (henüz yok)",
    )
    return system, user


def pick_topic(channel: Channel, history: History, rng: random.Random) -> str:
    done = {i.get("topic") for i in history.items if i.get("channel") == channel.slug}
    fresh = [t for t in channel.topics if t not in done]
    pool = fresh or channel.topics or [channel.niche]
    return rng.choice(pool)


def generate_with_llm(
    channel: Channel,
    history: History,
    *,
    clients: list[LLMClient] | None = None,
    rng: random.Random | None = None,
) -> VideoScript:
    rng = rng or random.Random()
    clients = clients if clients is not None else available_clients()
    if not clients:
        raise NoContent(
            "Kuyrukta yeni senaryo yok ve LLM anahtarı tanımlı değil "
            "(GEMINI_API_KEY, NVIDIA_API_KEY ya da GROQ_API_KEY ekleyin)."
        )
    topic = pick_topic(channel, history, rng)
    system, user = build_prompts(channel, topic, history.recent_titles(channel.slug))
    errors: list[str] = []
    for client in clients:
        for attempt in range(2):
            try:
                raw = client.chat(system, user if attempt == 0 else user + "\nSADECE JSON döndür.")
                data = parse_llm_json(raw)
                data.setdefault("topic", topic)
                script = from_dict(data, source="llm")
                script.id = f"{slugify(script.title, 40)}-{rng.randrange(16**4):04x}"
                log.info("Senaryo %s ile üretildi: %s", client.name, script.title)
                return script
            except (ScriptError, LLMUnavailable, KeyError) as exc:
                errors.append(f"{client.name}: {exc}")
                log.warning("LLM denemesi başarısız (%s): %s", client.name, exc)
                if isinstance(exc, LLMUnavailable):
                    break
    raise NoContent("LLM ile senaryo üretilemedi: " + " | ".join(errors))


def next_script(channel: Channel, history: History, *, prefer: str = "queue") -> VideoScript:
    if prefer == "queue":
        script = next_from_queue(channel, history)
        if script:
            return script
    return generate_with_llm(channel, history)
