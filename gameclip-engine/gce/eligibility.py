"""Rights and monetisation, reported as separate questions.

The user's rule, kept literally: counting videos is not the goal; meeting the
platforms' monetisation conditions is. And where the source's rights or the
monetisation standing is uncertain, that uncertainty is reported on its own
rather than folded into one optimistic verdict.

So nothing here returns a single "ready" flag. A clip has FOUR independent
standings, and a fifth question that is not about the clip at all:

  1. discovery        - we found it. Says nothing about anything else.
  2. acquisition      - may we take the file, by a permitted route?
  3. reuse            - may we edit it and publish the edit commercially?
  4. audio            - whose music is on it?
  5. channel standing - does the ACCOUNT meet the platform's monetisation
                        conditions? That is a property of the account and the
                        audience, never of one clip, and this module will not
                        pretend to know it.

Each answer is YES, NO or UNKNOWN. UNKNOWN is a real answer here, reported in
its own column, never quietly rounded to YES. No function in this module
promises that permission leads to money, or that any platform will act in a
particular way.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

# A licence code we accept as permitting a commercial edit on its own terms.
# PERMISSION means a human gave written permission, recorded separately.
COMMERCIAL_REUSE_LICENCES = {
    "CC0-1.0", "CC0", "PD", "PUBLIC-DOMAIN",
    "CC-BY-4.0", "CC-BY-3.0", "CC-BY-2.0", "CC-BY",
    "CC-BY-SA-4.0", "CC-BY-SA-3.0", "CC-BY-SA",
    "PERMISSION",
}
# Explicitly NOT commercial, whatever else is true of them.
NON_COMMERCIAL_LICENCES = {"CC-BY-NC", "CC-BY-NC-4.0", "CC-BY-NC-SA", "CC-BY-NC-ND",
                           "CC-BY-ND", "CC-BY-ND-4.0"}

PERMITTED_ACQUISITION = {"direct_file", "api_export", "explicit_permission"}


@dataclass
class Standing:
    """One source, five answers, kept apart."""
    source_id: int
    provider: str
    page_url: str
    discovery: str = "YES"            # it is in the table, so it was found
    acquisition: str = "UNKNOWN"
    reuse: str = "UNKNOWN"
    audio: str = "UNKNOWN"
    notes: list[str] = field(default_factory=list)

    @property
    def uncertain(self) -> bool:
        return "UNKNOWN" in (self.acquisition, self.reuse, self.audio)

    @property
    def blocked(self) -> bool:
        return "NO" in (self.acquisition, self.reuse, self.audio)

    @property
    def clear_for_monetised_edit(self) -> bool:
        """Every axis a YES. Still not a promise about money - see module docs."""
        return (self.acquisition, self.reuse, self.audio) == ("YES", "YES", "YES")


def _norm(code: str | None) -> str:
    return (code or "").strip().upper()


def reuse_standing(license_code: str | None, commercial_edit_ok: str,
                   redistribute_ok: str) -> tuple[str, list[str]]:
    """May we publish a commercial edit? Licence first, stored overrides next."""
    notes: list[str] = []
    code = _norm(license_code)

    if commercial_edit_ok == "NO" or redistribute_ok == "NO":
        return "NO", ["kayitta ticari kullanim veya yeniden dagitim NO olarak isaretli"]

    if code in NON_COMMERCIAL_LICENCES:
        return "NO", [f"{code} ticari kullanima veya turetmeye izin vermiyor"]
    if code in COMMERCIAL_REUSE_LICENCES:
        if commercial_edit_ok == "YES" and redistribute_ok == "YES":
            return "YES", [f"{code}; kayit da dogruluyor"]
        notes.append(f"{code} izin veriyor gorunuyor, ama kayitta dogrulanmadi "
                     f"(commercial_edit_ok={commercial_edit_ok}, "
                     f"redistribute_ok={redistribute_ok})")
        return "UNKNOWN", notes
    if commercial_edit_ok == "YES" and redistribute_ok == "YES":
        # Not a licence check: a person set both fields by hand. The note says
        # so, so this can never later be read as a verified licence.
        return "YES", [
            f"lisans '{code or 'yok'}' taninmiyor; iki alan da elle YES "
            f"yapilmis, yani bu sizin karariniz"]
    if not code:
        return "UNKNOWN", ["lisans bilinmiyor"]
    return "UNKNOWN", [f"{code} taninmiyor; elle karara baglanmali"]


def acquisition_standing(method: str, allowed: str,
                         file_url: str | None) -> tuple[str, list[str]]:
    """May we take the bytes? A separate question from may we reuse them."""
    if allowed == "NO":
        return "NO", ["kayitta indirme izni NO"]
    if method not in PERMITTED_ACQUISITION:
        return "UNKNOWN", [f"indirme yolu yok ({method}); bu kaynak yalniz kesif"]
    if not file_url:
        return "UNKNOWN", [f"{method} yolu var ama dosya adresi bos"]
    if allowed == "YES":
        return "YES", [f"{method}"]
    return "UNKNOWN", [f"{method} yolu var, izin alani dogrulanmadi"]


def audio_standing(music_status: str) -> tuple[str, list[str]]:
    if music_status in ("NONE", "GAME_AUDIO_ONLY", "LICENSED_FREE"):
        return "YES", [music_status]
    if music_status == "THIRD_PARTY":
        return "NO", ["ucuncu kisi muzigi var; bu hali ile ticari kurguya girmez"]
    return "UNKNOWN", ["ses durumu bilinmiyor"]


def standing_for_row(row: sqlite3.Row) -> Standing:
    st = Standing(source_id=row["id"], provider=row["provider"],
                  page_url=row["page_url"])
    st.acquisition, a = acquisition_standing(
        row["acquisition_method"], row["acquisition_allowed"], row["file_url"])
    st.reuse, r = reuse_standing(
        row["license_code"], row["commercial_edit_ok"], row["redistribute_ok"])
    st.audio, m = audio_standing(row["music_status"])
    st.notes = [f"indirme: {x}" for x in a] + [f"kullanim: {x}" for x in r] \
        + [f"ses: {x}" for x in m]
    return st


def survey(conn: sqlite3.Connection) -> list[Standing]:
    rows = conn.execute(
        "SELECT id,provider,page_url,file_url,license_code,commercial_edit_ok,"
        "redistribute_ok,acquisition_method,acquisition_allowed,music_status "
        "FROM sources ORDER BY id").fetchall()
    return [standing_for_row(r) for r in rows]


def channel_standing_questions() -> list[str]:
    """What the ACCOUNT must satisfy. Not measurable from this database.

    Deliberately phrased as questions. The thresholds are the platforms' to
    set and they change them; this project will not quote a number as if it
    were current, and will not claim monetisation is open or likely.
    """
    return [
        "Kanal/hesap platformun para kazanma programina kabul edildi mi? "
        "(basvuru ve inceleme platformun kararidir).",
        "Abone/takipci ve izlenme esikleri su an ne? Esikler degisir; "
        "guncel degeri platformun kendi sayfasindan okuyun.",
        "Icerik 'ozgun' sayiliyor mu? Baskasinin videosunu kirpmak cogu "
        "programda yetmez; kurgunun kendi katkisi olmali.",
        "Yeniden kullanilan icerik kurallarina uyuyor mu?",
        "Telif talebi veya topluluk kurali ihlali gecmisi var mi?",
        "Gelir icin gereken vergi/odeme bilgileri tamam mi?",
    ]


def to_text(standings: list[Standing]) -> str:
    """A report that keeps the axes apart, in Turkish, with no promises."""
    out: list[str] = []
    clear = [s for s in standings if s.clear_for_monetised_edit]
    unsure = [s for s in standings if s.uncertain and not s.blocked]
    blocked = [s for s in standings if s.blocked]

    out.append("Kaynak hakki ve para kazanma uygunlugu - AYRI raporlar\n")
    out.append(f"Toplam kaynak: {len(standings)}")
    out.append(f"  ticari kurguya acik  : {len(clear)}")
    out.append(f"  BELIRSIZ             : {len(unsure)}")
    out.append(f"  engelli              : {len(blocked)}")
    out.append("")
    out.append("Dort eksen ayri tutulur: bulmak, indirmek, ticari yeniden")
    out.append("kullanmak, ses. Birinin YES olmasi digerini soylemez.")
    out.append("")

    if not standings:
        out.append("Tabloda hic kaynak yok. Tarama henuz kullanilabilir aday")
        out.append("bulmadi, bu yuzden raporlanacak hak durumu da yok.")
    for title, group in (("TICARI KURGUYA ACIK", clear),
                         ("BELIRSIZ - elle karar gerekiyor", unsure),
                         ("ENGELLI", blocked)):
        if not group:
            continue
        out.append(f"-- {title} ({len(group)}) --")
        for s in group:
            out.append(f"  #{s.source_id} [{s.provider}] {s.page_url}")
            out.append(f"      indirme={s.acquisition}  kullanim={s.reuse}  "
                       f"ses={s.audio}")
            for n in s.notes:
                out.append(f"      - {n}")
        out.append("")

    out.append("-- HESAP DURUMU: bu veritabanindan olculemez --")
    out.append("Para kazanma bir klibin ozelligi degil, hesabin ozelligidir.")
    out.append("Asagidakileri bu proje bilemez; siz kontrol etmelisiniz:")
    for q in channel_standing_questions():
        out.append(f"  - {q}")
    out.append("")
    out.append("Bu rapor hicbir platformun ne yapacagini garanti etmez ve")
    out.append("para kazanmanin acilacagini soylemez. Yalnizca elimizdeki")
    out.append("kayitlarin ne dediğini, bilinmeyeni bilinmeyen olarak gosterir.")
    return "\n".join(out)
