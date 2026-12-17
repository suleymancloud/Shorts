import pytest

from shorts.script import ScriptError, from_dict, parse_llm_json, slugify

WORDS = " ".join(["kelime"] * 15)


def sample(**kw):
    d = {"title": "Başlık", "hook": "Kanca", "scenes": [{"text": WORDS}, {"text": WORDS}, {"text": WORDS}]}
    d.update(kw)
    return d


def test_from_dict_ok():
    s = from_dict(sample(), default_id="x")
    assert s.id == "x" and len(s.scenes) == 3
    assert len(s.narration.split()) == 45


def test_too_few_scenes():
    with pytest.raises(ScriptError):
        from_dict(sample(scenes=[{"text": WORDS}]))


def test_too_short():
    with pytest.raises(ScriptError):
        from_dict(sample(scenes=[{"text": "a"}, {"text": "b"}, {"text": "c"}]))


def test_parse_llm_json_fenced():
    raw = 'Tabii!\n```json\n{"title": "a", "scenes": []}\n```'
    assert parse_llm_json(raw)["title"] == "a"


def test_slugify_turkish():
    assert slugify("Eskişehir'in Çibörek Sırrı") == "eskisehir-in-ciborek-sirri"
