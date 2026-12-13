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
