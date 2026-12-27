from shorts.captions import Overlay, build_ass, chunk_words, tr_upper
from shorts.tts import Word, align, spread_words


def test_tr_upper():
    assert tr_upper("ılık iğde") == "ILIK İĞDE"


def test_spread_words_monotonic():
    ws = spread_words("bir iki üç dört beş", 0.0, 5.0)
    assert len(ws) == 5
    assert ws[0].start == 0.0 and abs(ws[-1].end - 5.0) < 1e-6
    assert all(a.end <= b.start + 1e-9 for a, b in zip(ws, ws[1:]))


def test_align_keeps_punctuation():
    b = [Word("Merhaba", 0.1, 0.5), Word("dünya", 0.6, 1.0)]
    out = align("Merhaba dünya!", b, 1.2)
    assert [w.text for w in out] == ["Merhaba", "dünya!"]
    assert out[1].start == 0.6


def test_chunks_break_on_punctuation():
    ws = spread_words("Bir iki. Üç dört beş altı", 0, 6)
    chunks = chunk_words(ws)
    assert [w.text for w in chunks[0]] == ["Bir", "iki."]


def _times(line):
    parts = line.split(",")
    def sec(t):
        h, m, s = t.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    return sec(parts[1]), sec(parts[2])


def test_caption_events_do_not_overlap():
    ws = spread_words("Eskişehir'de bir semt var ki, sokaklarına girince kendini başka bir yüzyılda sanıyorsun.", 0, 6)
    ass = build_ass(ws, Overlay("Kanca", "İndir", 5.0, 7.0))
    events = [_times(l) for l in ass.splitlines() if l.startswith("Dialogue: 1,")]
    assert events
    for (s1, e1), (s2, e2) in zip(events, events[1:]):
        assert e1 <= s2 + 1e-6
