import json
import random

from shorts.config import Channel
from shorts.state import History
from shorts.writer import generate_with_llm, next_from_queue

SCRIPT = {
    "title": "Test başlığı",
    "hook": "Kanca",
    "tags": ["a", "b"],
    "scenes": [{"text": " ".join(["kelime"] * 15), "image_query": "x", "stock_query": "y"} for _ in range(4)],
}


class FakeLLM:
    name = "fake"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def chat(self, system, user, **kw):
        self.calls += 1
        return self.replies.pop(0)


def make_channel(tmp_path):
    q = tmp_path / "queue"
    q.mkdir()
    return Channel(slug="t", name="T", topics=["konu"], queue_dir=str(q))


def test_queue_then_skip_used(tmp_path):
    ch = make_channel(tmp_path)
    import yaml

    (ch.queue_path / "001-a.yaml").write_text(yaml.safe_dump(SCRIPT, allow_unicode=True), encoding="utf-8")
    (ch.queue_path / "002-b.yaml").write_text(yaml.safe_dump(SCRIPT, allow_unicode=True), encoding="utf-8")
    h = History(tmp_path / "h.json")
    assert next_from_queue(ch, h).id == "001-a"
    h.add("t", "001-a", "x")
    assert next_from_queue(ch, h).id == "002-b"
    h.add("t", "002-b", "x")
    assert next_from_queue(ch, h) is None


def test_llm_retry_on_bad_json(tmp_path):
    ch = make_channel(tmp_path)
    h = History(tmp_path / "h.json")
    fake = FakeLLM(["bozuk cevap", "```json\n" + json.dumps(SCRIPT, ensure_ascii=False) + "\n```"])
    s = generate_with_llm(ch, h, clients=[fake], rng=random.Random(0))
    assert s.source == "llm" and s.topic == "konu" and fake.calls == 2
