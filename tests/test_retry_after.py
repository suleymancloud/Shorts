from shorts.sources.base import retry_after


def test_retry_after_uses_header_and_caps():
    assert retry_after("5", 0) == 5
    assert retry_after("600", 0) == 60
    assert retry_after(None, 0) == 15
    assert retry_after("Wed, 21 Oct 2015 07:28:00 GMT", 1) == 30
    assert retry_after("0", 0) == 1


def test_new_games_configured():
    import yaml
    g = yaml.safe_load(open("channels/bulunan.yaml", encoding="utf-8"))["games"]
    assert g["pubg"]["publisher_ok"] is False
    assert g["rocket_league"]["publisher_ok"] and g["fall_guys"]["publisher_ok"]
    assert "Epic" in g["fall_guys"]["disclaimer"]


def test_tag_list_keeps_only_visible():
    from shorts import editorial
    data = {"visible_summary": "Shelly showdown son çember", "characters_seen": ["Shelly"]}
    rev = {"tags": ["Shelly", "Showdown", "Spike", "clutch", "#Brawl Stars"]}
    out = editorial.tag_list(rev, data, "Brawl Stars gameplay", ["Brawl Stars", "Supercell"])
    assert out[:2] == ["Brawl Stars", "Supercell"]
    assert "Shelly" in out and "Showdown" in out and "clutch" in out
    assert "Spike" not in out


def test_metadata_uses_review_tags():
    from shorts.config import load_channel
    from shorts.found import build_metadata
    from shorts.sources import Candidate
    ch = load_channel("channels/bulunan.yaml")
    c = Candidate(provider="internet_archive", id="x", title="Brawl Stars", page_url="https://archive.org/details/x",
                  licence="CC0", game="brawl")
    m = build_metadata(c, ch, 0, 20, None, titles={"curiosity": "Shelly son anda kaçtı mı? 💥"},
                       desc="Son çemberde Shelly tek başına kaldı. Sen olsan kaçar mıydın?",
                       tags=["Brawl Stars", "Supercell", "Shelly", "Showdown"])
    assert "#shelly" in m.description and "#brawlstars" in m.description
    assert "Shelly" in m.tags and "Brawl Stars" in m.tags
    assert "Supercell" in m.description  # disclaimer kalır


def test_tag_list_splits_string_tags_and_drops_letters():
    from shorts import editorial
    data = {"visible_summary": "Halo Promethean combat", "characters_seen": []}
    rev = {"tags": "Halo, Promethean"}
    out = editorial.tag_list(rev, data, "Halo 4 gameplay", ["Halo", "Xbox"])
    assert out == ["Halo", "Xbox", "Promethean"]
    assert all(len(t) > 1 for t in out)
