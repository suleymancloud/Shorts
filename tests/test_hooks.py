from shorts import hooks

CHECK = {"visible_summary": "Brawl Stars Duo Showdown with Frank", "mode_seen": "Duo Showdown",
         "characters_seen": ["Frank"], "notable_moments": ["final showdown starts"],
         "hook_title_tr": "Frank son çatışmada ne yaptı? 😱 Part 1",
         "hook_line_tr": "Duo Showdown'da son iki takım kaldı, sonunu izle."}


def test_strip_parts():
    assert hooks.strip_parts("Brawl Stars #1 - VinciTeo00 YT") == "Brawl Stars - VinciTeo00 YT"
    assert hooks.strip_parts("Mortis Team Wipe Part 2") == "Mortis Team Wipe"
    assert hooks.strip_parts("Roblox Obby (Bölüm 3)") == "Roblox Obby"


def test_hook_title_adds_label_and_drops_part():
    t = hooks.hook_title(CHECK, "Brawl Stars", "Brawl Stars #1 - VinciTeo00 YT")
    assert t.startswith("Brawl Stars: Frank son çatışmada")
    assert "part" not in t.lower()


def test_hook_title_rejects_unseen_claims():
    bad = dict(CHECK, hook_title_tr="Frank 1v5 yaptı, 10 kill!")
    assert hooks.hook_title(bad, "Brawl Stars", "Brawl Stars #1") is None
    ok = dict(CHECK, hook_title_tr="Frank 1v5 yaptı!", notable_moments=["1v5 fight"])
    assert hooks.hook_title(ok, "Brawl Stars", "x") is not None


def test_hook_none_without_check():
    assert hooks.hook_title(None, "Roblox", "x") is None
    assert hooks.hook_line({}, "x") is None


def test_mod_titles_held():
    from shorts.found import MOD_RE
    assert MOD_RE.search("BRAWL STARS MODDATO - VinciTeo00 YT")
    assert MOD_RE.search("Nulls Brawl private server")
    assert not MOD_RE.search("Brawl Stars Mortis Team Wipe")
    assert not MOD_RE.search("Roblox Escape The Hospital Obby (Gameplay)")
