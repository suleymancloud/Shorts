"""Owner approval panel. stdlib only, binds to localhost by default.

Everything the owner must see before approving is on one page: the video that
would be published, both platforms' texts, the game/character/event verification
state, the source and its rights state, the targets and the publish window.

Three actions: approve and queue / request changes / reject.
An approval is signed over the exact package (see gce.approval).
"""
from __future__ import annotations

import html
import json
import sqlite3
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import approval as ap
from .. import db, games
from ..config import Config
from ..timeutil import to_display, utc_iso
from . import auth

CSS = """
*{box-sizing:border-box}
body{font:16px/1.55 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;
     background:#11141a;color:#e8eaf0;-webkit-text-size-adjust:100%}
header{padding:10px 14px;background:#1a1f28;border-bottom:1px solid #2b323f;
       display:flex;gap:10px;align-items:center;flex-wrap:wrap;
       position:sticky;top:0;z-index:5}
header b{font-size:16px}.sp{flex:1}
main{max-width:1000px;margin:0 auto;padding:14px}
.card{background:#171c25;border:1px solid #2b323f;border-radius:12px;padding:14px;
      margin-bottom:14px}
.row{display:flex;gap:16px;flex-wrap:wrap}.col{flex:1;min-width:260px}
video{width:100%;max-width:340px;background:#000;border-radius:10px;display:block}
label{display:block;font-size:12px;text-transform:uppercase;letter-spacing:.04em;
      color:#8b95a7;margin:10px 0 4px}
input[type=text],textarea,select{width:100%;padding:11px;background:#0e1218;color:#e8eaf0;
      border:1px solid #333c4b;border-radius:8px;font:inherit}
textarea{min-height:90px;resize:vertical}
/* 44px min target, so the buttons are usable with a thumb */
button{min-height:44px;padding:11px 16px;border-radius:8px;border:1px solid #3a4454;
       background:#222a35;color:#e8eaf0;cursor:pointer;font:inherit}
.actions{display:flex;gap:10px;flex-wrap:wrap}
.actions button{flex:1 1 150px}
button.go{background:#1d6f3f;border-color:#2b8f54}button.warn{background:#6b5618;border-color:#8f7421}
button.no{background:#6e2626;border-color:#8f3030}
.tag{display:inline-block;padding:3px 9px;border-radius:999px;font-size:12px;
     border:1px solid #3a4454;margin:0 6px 6px 0}
.v-VERIFIED{background:#14341f;border-color:#2b8f54}.v-NEEDS_OWNER_CHECK{background:#3a2f10;border-color:#8f7421}
.v-UNVERIFIED{background:#2a2f3a}
.s-USABLE{background:#14341f;border-color:#2b8f54}.s-SOURCE_REVIEW_REQUIRED{background:#3a2f10;border-color:#8f7421}
.s-REJECTED{background:#3a1616;border-color:#8f3030}
.ok{background:#14341f;border-color:#2b8f54}.sim{background:#3a2f10;border-color:#8f7421}
.muted{color:#8b95a7;font-size:13px}
.warnbox{background:#3a2f10;border:1px solid #8f7421;padding:11px;border-radius:10px;
         margin-bottom:12px}
table{width:100%;border-collapse:collapse}
td,th{text-align:left;padding:8px 8px;border-bottom:1px solid #242c38;font-size:14px}
a{color:#7fb4ff}
nav a{display:inline-block;margin-right:14px;padding:6px 0}
/* On a phone every table becomes a stack of labelled lines instead of scrolling
   sideways. The label comes from each cell's data-l attribute. */
@media (max-width:640px){
  main{padding:10px}
  .card{padding:12px}
  table,tbody,tr,td{display:block;width:100%}
  thead{display:none}
  tr{border:1px solid #2b323f;border-radius:10px;margin-bottom:10px;padding:6px 10px}
  td{border:0;padding:4px 0;display:flex;gap:10px;justify-content:space-between}
  td:before{content:attr(data-l);color:#8b95a7;font-size:12px;text-transform:uppercase;
            flex:0 0 42%}
  video{max-width:100%}
}
"""


def _page(body: str, title: str = "GameClip") -> bytes:
    return (f"<!doctype html><html><head><meta charset=utf-8>"
            f"<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head>"
            f"<body>{body}</body></html>").encode("utf-8")


TR_STATUS = {
    "REVIEW_REQUIRED": "ONAY BEKLİYOR", "CHANGES_REQUESTED": "DÜZELTME İSTENDİ",
    "QUEUED": "KUYRUKTA", "APPROVED": "ONAYLANDI", "REJECTED": "REDDEDİLDİ",
    "PUBLISHED": "YAYINLANDI",
}
TR_VERIFY = {
    "VERIFIED": "DOĞRULANDI", "NEEDS_OWNER_CHECK": "KONTROL GEREKLİ",
    "UNVERIFIED": "DOĞRULANMADI",
}
TR_SOURCE = {
    "USABLE": "KULLANILABİLİR", "SOURCE_REVIEW_REQUIRED": "İNCELEME GEREKLİ",
    "REJECTED": "REDDEDİLDİ", "PARKED": "BEKLETİLDİ",
}
TR_INTENT = {
    "PENDING": "BEKLİYOR", "PUBLISHED": "YAYINLANDI",
    "PUBLISH_UNKNOWN": "SONUÇ BİLİNMİYOR", "REFUSED_BY_PLATFORM": "PLATFORM REDDETTİ",
}


def _disp(value, tz) -> str:
    """Local time for a stored UTC string, and a dash for nothing at all."""
    if not value:
        return "-"
    try:
        return to_display(value, tz)
    except Exception:                               # noqa: BLE001
        return str(value)


def _e(v) -> str:
    return html.escape("" if v is None else str(v))


class Handler(BaseHTTPRequestHandler):
    server_version = "GameClipPanel/0.1"
    cfg: Config
    db_path: Path

    # ---------- plumbing ----------
    def log_message(self, fmt, *args):  # quieter default log
        return

    def _conn(self) -> sqlite3.Connection:
        return db.open_db(self.db_path)

    def _cookie(self, name: str) -> str | None:
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return None

    def _send(self, body: bytes, status=HTTPStatus.OK, ctype="text/html; charset=utf-8",
              headers: list[tuple[str, str]] | None = None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (headers or []):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _redirect(self, to: str, headers=None):
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", to)
        for k, v in (headers or []):
            self.send_header(k, v)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _form(self) -> dict[str, str]:
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n).decode("utf-8", "replace")
        return {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}

    def _session(self, conn):
        return auth.live_session(conn, self._cookie("gce_sid"))

    # ---------- routes ----------
    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        conn = self._conn()
        try:
            if path == "/login":
                return self._send(self._login_page())
            sess = self._session(conn)
            if not sess:
                return self._redirect("/login")
            if path == "/":
                return self._send(self._queue_page(conn, sess))
            if path.startswith("/draft/"):
                return self._send(self._draft_page(conn, sess, int(path.split("/")[2])))
            if path.startswith("/media/"):
                return self._serve_media(conn, int(path.split("/")[2]))
            return self._send(_page("<main><div class=card>bulunamadı</div></main>"),
                              HTTPStatus.NOT_FOUND)
        finally:
            conn.close()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        conn = self._conn()
        try:
            form = self._form()
            if path == "/login":
                return self._do_login(conn, form)
            sess = self._session(conn)
            if not sess:
                return self._redirect("/login")
            if not auth.csrf_ok(self.cfg.panel_session_secret, sess["id"], form.get("csrf")):
                return self._send(_page("<main><div class=card>CSRF kontrolü başarısız</div></main>"),
                                  HTTPStatus.FORBIDDEN)
            if path == "/logout":
                auth.revoke_session(conn, sess["id"])
                return self._redirect("/login", [("Set-Cookie", "gce_sid=; Max-Age=0; Path=/")])
            if path == "/decide":
                return self._do_decide(conn, sess, form)
            return self._send(_page("<main><div class=card>bulunamadı</div></main>"),
                              HTTPStatus.NOT_FOUND)
        finally:
            conn.close()

    # ---------- login ----------
    def _login_page(self, error: str = "") -> bytes:
        msg = f"<div class=warnbox>{_e(error)}</div>" if error else ""
        return _page(
            "<main><div class=card><b>GameClip panel</b>" + msg +
            "<form method=post action=/login>"
            "<label>kullanıcı</label><input type=text name=user autocomplete=username>"
            "<label>parola</label><input type=text name=password "
            "style='-webkit-text-security:disc' autocomplete=current-password>"
            "<p><button class=go type=submit>giriş yap</button></p></form></div></main>",
            "GameClip login")

    def _do_login(self, conn, form):
        cfg = self.cfg
        if not cfg.panel_password_hash or not cfg.panel_session_secret:
            return self._send(self._login_page(
                "panel is not configured: run `python3 -m gce.cli panel-set-password` "
                "and put both lines in .env"), HTTPStatus.SERVICE_UNAVAILABLE)
        ok = (form.get("user", "") == cfg.panel_user
              and auth.verify_password(form.get("password", ""), cfg.panel_password_hash))
        if not ok:
            db.audit(conn, "anonymous", "panel_login_failed")
            return self._send(self._login_page("kullanıcı adı veya parola hatalı"),
                              HTTPStatus.UNAUTHORIZED)
        sid = auth.new_session(conn, cfg.panel_user)
        db.audit(conn, f"owner:{cfg.panel_user}", "panel_login")
        return self._redirect("/", [("Set-Cookie",
                                     f"gce_sid={sid}; HttpOnly; SameSite=Strict; Path=/")])

    # ---------- queue ----------
    def _queue_page(self, conn, sess) -> bytes:
        """The dashboard: what was found, what was edited, what went out."""
        drafts = conn.execute(
            "SELECT d.id,d.status,d.edit_profile,d.version,d.updated_at,"
            "d.publish_blocked_reason,a.label AS asset_label,a.publish_scope,"
            "a.is_technical_test,m.youtube_title,m.verification_status "
            "FROM drafts d JOIN assets a ON a.id=d.asset_id "
            "LEFT JOIN draft_metadata m ON m.draft_id=d.id "
            "ORDER BY CASE d.status WHEN 'REVIEW_REQUIRED' THEN 0 WHEN 'CHANGES_REQUESTED' "
            "THEN 1 ELSE 2 END, d.id DESC LIMIT 100").fetchall()
        found = conn.execute(
            "SELECT s.id,s.provider,s.page_url,s.title_hint,s.creator,s.license_code,"
            "s.acquisition_method,s.status,s.status_reason,s.parked_reason,"
            "g.name AS game_name FROM sources s LEFT JOIN games g ON g.id=s.game_id "
            "ORDER BY s.id DESC LIMIT 50").fetchall()
        schedule = conn.execute(
            "SELECT i.id,i.platform,i.account_id,i.state,i.not_before,i.last_error,"
            "ap.publish_from,ap.publish_to,ap.draft_id,m.youtube_title "
            "FROM publish_intents i JOIN approvals ap ON ap.id=i.approval_id "
            "LEFT JOIN draft_metadata m ON m.draft_id=ap.draft_id "
            "WHERE i.state NOT IN ('PUBLISHED') ORDER BY i.id DESC LIMIT 50").fetchall()
        results = conn.execute(
            "SELECT p.id,p.platform,p.remote_media_id,p.permalink,p.published_at,"
            "p.is_simulated,p.produced_by,ap.draft_id,m.youtube_title "
            "FROM publications p JOIN publish_intents i ON i.id=p.intent_id "
            "JOIN approvals ap ON ap.id=i.approval_id "
            "LEFT JOIN draft_metadata m ON m.draft_id=ap.draft_id "
            "ORDER BY p.id DESC LIMIT 50").fetchall()

        stopped, why = db.is_stopped(conn)
        warn = (f"<div class=warnbox><b>Acil durdurma AÇIK:</b> {_e(why)}</div>"
                if stopped else "")
        if self.cfg.dry_run:
            warn += ("<div class=warnbox><b>DRY_RUN açık.</b> Onayladığınızda paket kuyruğa "
                     "girer, ama hiçbir yükleme veya yayın çağrısı yapılmaz.</div>")

        b = [f"<header><b>GameClip</b>"
             f"<span class=muted>onay bekleyen {db.pending_review_count(conn)}/"
             f"{self.cfg.max_pending_review}</span><span class=sp></span>"
             f"<form method=post action=/logout>"
             f"<input type=hidden name=csrf value="
             f"{auth.csrf_token(self.cfg.panel_session_secret, sess['id'])}>"
             f"<button type=submit>çıkış</button></form></header><main>",
             "<nav><a href='#editler'>Editler</a><a href='#bulunan'>Bulunan videolar</a>"
             "<a href='#takvim'>Yayın takvimi</a><a href='#sonuclar'>Yayın sonuçları</a>"
             "</nav>", warn]

        # ---- otomatik hazırlanan editler
        b.append("<div class=card id=editler><b>Otomatik hazırlanan editler</b>")
        if not drafts:
            b.append("<p class=muted>Henüz edit yok. Önce tarama, sonra render işçisi "
                     "çalıştırılınca taslaklar buraya ONAY BEKLİYOR olarak düşer.</p>")
        else:
            b.append("<table><thead><tr><th>#</th><th>başlık</th><th>doğrulama</th>"
                     "<th>profil</th><th>durum</th><th></th></tr></thead><tbody>")
            for r in drafts:
                test = ("<span class='tag sim'>TEKNİK TEST</span>"
                        if r["is_technical_test"] else "")
                label = (f" <span class=tag>{_e(r['asset_label'])}</span>"
                         if r["asset_label"] and not r["is_technical_test"] else "")
                blocked = ("<br><span class='tag s-SOURCE_REVIEW_REQUIRED'>yayın kapalı"
                           "</span>" if r["publish_blocked_reason"] else "")
                b.append(
                    f"<tr><td data-l='#'>{r['id']}</td>"
                    f"<td data-l='Başlık'>{_e(r['youtube_title'] or '-')}</td>"
                    f"<td data-l='Doğrulama'>"
                    f"<span class='tag v-{_e(r['verification_status'] or 'UNVERIFIED')}'>"
                    f"{_e(TR_VERIFY.get(r['verification_status'], r['verification_status'] or 'DOĞRULANMADI'))}"
                    f"</span>{test}</td>"
                    f"<td data-l='Profil'>{_e(r['edit_profile'])} v{r['version']}{label}</td>"
                    f"<td data-l='Durum'>{_e(TR_STATUS.get(r['status'], r['status']))}"
                    f"{blocked}</td>"
                    f"<td data-l=''><a href=/draft/{r['id']}>aç</a></td></tr>")
            b.append("</tbody></table>")
        b.append("</div>")

        # ---- bulunan videolar
        b.append("<div class=card id=bulunan><b>Bulunan videolar</b>")
        if not found:
            b.append("<p class=muted>Henüz kaynak bulunamadı. <code>gce scan</code> "
                     "çalıştırın; sağlayıcı engelliyse rapor bunu tek tek söyler.</p>")
        else:
            b.append("<table><thead><tr><th>#</th><th>kaynak</th><th>başlık</th>"
                     "<th>lisans</th><th>indirme</th><th>durum</th></tr></thead><tbody>")
            for r in found:
                b.append(
                    f"<tr><td data-l='#'>{r['id']}</td>"
                    f"<td data-l='Sağlayıcı'>{_e(r['provider'])}</td>"
                    f"<td data-l='Başlık'><a href=\"{_e(r['page_url'])}\" target=_blank "
                    f"rel='noreferrer nofollow'>{_e(r['title_hint'] or r['page_url'])}</a>"
                    f"<br><span class=muted>{_e(r['creator'] or '')}</span></td>"
                    f"<td data-l='Lisans'>{_e(r['license_code'] or '-')}</td>"
                    f"<td data-l='İndirme'>{_e(r['acquisition_method'])}</td>"
                    f"<td data-l='Durum'><span class='tag s-{_e(r['status'])}'>"
                    f"{_e(TR_SOURCE.get(r['status'], r['status']))}</span>"
                    f"<br><span class=muted>"
                    f"{_e((r['parked_reason'] or r['status_reason'] or '')[:120])}"
                    f"</span></td></tr>")
            b.append("</tbody></table>")
        b.append("</div>")

        # ---- yayın takvimi
        b.append("<div class=card id=takvim><b>Yayın takvimi</b>"
                 "<p class=muted>Onaylanmış ama henüz yayınlanmamış paketler. "
                 f"Saatler {_e(self.cfg.display_tz)} olarak gösterilir, UTC saklanır.</p>")
        if not schedule:
            b.append("<p class=muted>Kuyrukta bekleyen yayın yok.</p>")
        else:
            b.append("<table><thead><tr><th>taslak</th><th>platform</th><th>pencere</th>"
                     "<th>durum</th></tr></thead><tbody>")
            for r in schedule:
                win = "herhangi bir zaman"
                if r["publish_from"] or r["publish_to"]:
                    win = (f"{_e(_disp(r['publish_from'], self.cfg.display_tz))} → "
                           f"{_e(_disp(r['publish_to'], self.cfg.display_tz))}")
                b.append(
                    f"<tr><td data-l='Taslak'><a href=/draft/{r['draft_id']}>#"
                    f"{r['draft_id']}</a> {_e((r['youtube_title'] or '')[:40])}</td>"
                    f"<td data-l='Platform'>{_e(r['platform'])}<br>"
                    f"<span class=muted>{_e(r['account_id'])}</span></td>"
                    f"<td data-l='Pencere'>{win}</td>"
                    f"<td data-l='Durum'>{_e(TR_INTENT.get(r['state'], r['state']))}"
                    f"<br><span class=muted>{_e((r['last_error'] or '')[:110])}</span>"
                    f"</td></tr>")
            b.append("</tbody></table>")
        b.append("</div>")

        # ---- yayın sonuçları
        b.append("<div class=card id=sonuclar><b>YouTube ve Instagram yayın sonuçları</b>")
        if not results:
            b.append("<p class=muted>Hiçbir şey yayınlanmadı.</p>")
        else:
            b.append("<table><thead><tr><th>platform</th><th>kimlik</th><th>bağlantı</th>"
                     "<th>zaman</th><th>tür</th></tr></thead><tbody>")
            for r in results:
                sim = bool(r["is_simulated"])
                kind = ("<span class='tag sim'>SİMÜLASYON - yayınlanmadı</span>" if sim
                        else "<span class='tag ok'>GERÇEK YAYIN</span>")
                link = (f"<a href=\"{_e(r['permalink'])}\" target=_blank "
                        f"rel='noreferrer nofollow'>aç</a>" if r["permalink"] and not sim
                        else "<span class=muted>-</span>")
                b.append(
                    f"<tr><td data-l='Platform'>{_e(r['platform'])}</td>"
                    f"<td data-l='Kimlik'><code>{_e(r['remote_media_id'])}</code><br>"
                    f"<span class=muted>{_e(r['produced_by'])}</span></td>"
                    f"<td data-l='Bağlantı'>{link}</td>"
                    f"<td data-l='Zaman'>"
                    f"{_e(_disp(r['published_at'], self.cfg.display_tz))}</td>"
                    f"<td data-l='Tür'>{kind}</td></tr>")
            b.append("</tbody></table>")
        b.append("</div></main>")
        return _page("".join(b), "GameClip panosu")

    # ---------- one draft ----------
    def _draft_page(self, conn, sess, draft_id: int, note: str = "") -> bytes:
        d = conn.execute(
            "SELECT d.*, a.duration_s, a.width, a.height, a.has_audio, a.source_id, "
            "a.publish_scope, a.publish_scope_reason, a.label AS asset_label, "
            "a.rights_basis, a.acquisition_method, a.origin_url "
            "FROM drafts d JOIN assets a ON a.id=d.asset_id WHERE d.id=?",
            (draft_id,)).fetchone()
        if not d:
            return _page("<main><div class=card>böyle bir taslak yok</div></main>")
        m = conn.execute("SELECT * FROM draft_metadata WHERE draft_id=?", (draft_id,)).fetchone()
        s = conn.execute(
            "SELECT s.*, g.name AS game_name, g.publisher, g.publisher_policy_state "
            "FROM sources s LEFT JOIN games g ON g.id=s.game_id WHERE s.id=?",
            (d["source_id"],)).fetchone()
        csrf = auth.csrf_token(self.cfg.panel_session_secret, sess["id"])
        tags = " ".join(json.loads(m["hashtags"]) if m and m["hashtags"] else [])
        live = conn.execute(
            "SELECT id, package_hash, approved_at FROM approvals "
            "WHERE draft_id=? AND revoked_at IS NULL ORDER BY id DESC LIMIT 1",
            (draft_id,)).fetchone()

        notebox = f"<div class=warnbox>{_e(note)}</div>" if note else ""
        if d["asset_label"]:
            notebox = (f"<div class=warnbox><b>{_e(d['asset_label'])}</b> &mdash; bu gerçek oyun "
                       f"görüntüsü DEĞİLDİR. Yalnızca render ve paneli doğrulamak için "
                       f"vardır ve canlı yayına yetki vermez.</div>"
                       + notebox)
        if d["publish_blocked_reason"]:
            notebox += (f"<div class=warnbox><b>Bu taslak için yayın kapalı.</b><br>"
                        f"{_e(d['publish_blocked_reason'])}<br>"
                        f"Önizlemeyi izleyip metni düzeltebilirsiniz; kullanım hakkı "
                        f"gerçekten kapsanana kadar platform onayı reddedilir.</div>")
        approved_box = ""
        if live:
            approved_box = (f"<div class=card>Onaylandı: "
                            f"{_e(to_display(live['approved_at'], self.cfg.display_tz))} "
                            f"&middot; paket <code>{_e(live['package_hash'][:16])}…</code>"
                            f"<p class=muted>Aşağıdaki herhangi bir alanı değiştirmek bu onayı "
                            f"iptal eder ve taslağı yeniden incelemeye gönderir.</p></div>")

        video = (f"<video controls preload=metadata src=/media/{draft_id}></video>"
                 if d["video_path"] else "<div class=muted>henüz render edilmiş video yok</div>")

        return _page(f"""
<header><b>GameClip</b><span class=muted>taslak #{draft_id} &middot; {_e(TR_STATUS.get(d['status'], d['status']))}</span>
<span class=sp></span><a href=/>&larr; panoya dön</a></header><main>{notebox}{approved_box}
<div class=card><div class=row>
 <div class=col style="max-width:360px">{video}
   <p class=muted>{_e(d['edit_profile'])} v{d['version']} &middot;
   {_e(d['width'])}x{_e(d['height'])} &middot; {_e(d['duration_s'])}s &middot;
   ses: {'var' if d['has_audio'] else 'yok'}</p>
   <p class=muted>video sha256 <code>{_e((d['video_sha256'] or '')[:16])}…</code></p>
 </div>
 <div class=col>
  <b>Kaynak ve haklar</b>
  <p><span class='tag s-{_e(s['status'] if s else 'REJECTED')}'>
     {_e(TR_SOURCE.get(s['status'], s['status']) if s else 'kaynak yok')}</span>
     <span class=tag>üretici: {_e(s['publisher_policy_state'] if s else '-')}</span>
     <span class=tag>lisans: {_e((s['license_code'] if s else None) or '-')}</span>
     <span class=tag>indirme: {_e(d['acquisition_method'])}</span>
     <span class=tag>kapsam: {_e(d['publish_scope'])}</span>
     <span class=tag>dayanak: {_e(d['rights_basis'])}</span></p>
  <p class=muted>{_e(d['publish_scope_reason'])}</p>
  <p class=muted>{_e(s['game_name'] if s else '-')} &middot; {_e(s['publisher'] if s else '-')}
   <br><a href="{_e(s['page_url'] if s else '#')}" rel="noreferrer nofollow"
    target=_blank>kaynak sayfası</a></p>
  <p class=muted>{_e(s['status_reason'] if s else '')}</p>
 </div></div></div>

<form method=post action=/decide>
<input type=hidden name=csrf value={csrf}>
<input type=hidden name=draft_id value={draft_id}>
<div class=card>
 <b>Doğrulama</b>
 <p><span class='tag v-{_e(m['verification_status'] if m else 'UNVERIFIED')}'>
    {_e(TR_VERIFY.get(m['verification_status'] if m else 'UNVERIFIED', 'DOĞRULANMADI'))}</span></p>
 <div class=row>
  <div class=col><label>oyun</label>
    <input type=text name=game value="{_e(m['game'] if m else '')}"></div>
  <div class=col><label>karakter</label>
    <input type=text name=character value="{_e(m['character'] if m else '')}"></div>
  <div class=col><label>olay</label>
    <input type=text name=event value="{_e(m['event'] if m else '')}"></div>
 </div>
 <label>videoda gerçekten ne görüldü (olay kanıtı)</label>
 <textarea name=event_evidence>{_e(m['event_evidence'] if m else '')}</textarea>
</div>

<div class=card>
 <b>YouTube</b>
 <label>başlık</label>
 <input type=text name=youtube_title maxlength=100
   value="{_e(m['youtube_title'] if m else '')}">
 <label>açıklama</label>
 <textarea name=youtube_description>{_e(m['youtube_description'] if m else '')}</textarea>
 <p class=muted>onaylanan paketlerin gizliliği: {_e(self.cfg.youtube_default_privacy)}</p>
</div>

<div class=card>
 <b>Instagram</b>
 <label>açıklama metni</label>
 <textarea name=instagram_caption>{_e(m['instagram_caption'] if m else '')}</textarea>
 <label>hashtagler (boşlukla ayrılmış)</label>
 <input type=text name=hashtags value="{_e(tags)}">
</div>

<div class=card>
 <b>Hedefler ve zamanlama</b>
 <div class=row>
  <div class=col><label>nereye yayınlansın</label>
   <p><label style="text-transform:none"><input type=checkbox name=t_youtube checked>
      YouTube {_e(self.cfg.youtube_channel_id or '(kanal bağlı değil)')}</label>
     <label style="text-transform:none"><input type=checkbox name=t_instagram>
      Instagram {_e(self.cfg.ig_user_id or '(hesap bağlı değil)')}</label></p></div>
  <div class=col><label>pencere başlangıcı (UTC)</label>
   <input type=text name=publish_from placeholder="2026-12-11T09:00:00Z">
   <label>pencere bitişi (UTC)</label>
   <input type=text name=publish_to placeholder="2026-12-11T21:00:00Z">
   <p class=muted>size {_e(self.cfg.display_tz)} olarak gösterilir, UTC saklanır</p></div>
 </div>
</div>

<div class="card actions">
 <button class=go  name=action value=approve type=submit>Onayla ve kuyruğa al</button>
 <button class=warn name=action value=changes type=submit>Düzenleme iste</button>
 <button class=no   name=action value=reject  type=submit>Reddet</button>
</div></form></main>""", f"taslak #{draft_id}")

    # ---------- decide ----------
    def _do_decide(self, conn, sess, form):
        draft_id = int(form.get("draft_id", "0"))
        action = form.get("action", "")
        subject = sess["subject"]
        d = conn.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
        if not d:
            return self._send(_page("<main><div class=card>böyle bir taslak yok</div></main>"),
                              HTTPStatus.NOT_FOUND)

        if action == "reject":
            conn.execute("UPDATE drafts SET status='REJECTED', updated_at=? WHERE id=?",
                         (utc_iso(), draft_id))
            ap.invalidate_on_change(conn, draft_id, "owner rejected")
            conn.execute("UPDATE drafts SET status='REJECTED', updated_at=? WHERE id=?",
                         (utc_iso(), draft_id))
            db.audit(conn, f"owner:{subject}", "reject", f"draft:{draft_id}")
            return self._redirect("/")

        # Persist the owner's edits first; they are part of the approved package.
        tags = [t if t.startswith("#") else "#" + t
                for t in (form.get("hashtags", "") or "").split() if t.strip()]
        conn.execute(
            "INSERT INTO draft_metadata(draft_id,game,character,event,event_evidence,"
            "verification_status,youtube_title,youtube_description,instagram_caption,"
            "hashtags,edited_by_owner,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,1,?) "
            "ON CONFLICT(draft_id) DO UPDATE SET game=excluded.game,"
            "character=excluded.character,event=excluded.event,"
            "event_evidence=excluded.event_evidence,"
            "verification_status=excluded.verification_status,"
            "youtube_title=excluded.youtube_title,"
            "youtube_description=excluded.youtube_description,"
            "instagram_caption=excluded.instagram_caption,hashtags=excluded.hashtags,"
            "edited_by_owner=1,updated_at=excluded.updated_at",
            (draft_id, form.get("game"), form.get("character"), form.get("event"),
             form.get("event_evidence"),
             "VERIFIED" if (form.get("event") or "").strip() else "UNVERIFIED",
             form.get("youtube_title", ""), form.get("youtube_description", ""),
             form.get("instagram_caption", ""), json.dumps(tags), utc_iso()),
        )

        if action == "changes":
            ap.invalidate_on_change(conn, draft_id, "owner requested changes")
            conn.execute("UPDATE drafts SET status='CHANGES_REQUESTED', updated_at=? WHERE id=?",
                         (utc_iso(), draft_id))
            db.audit(conn, f"owner:{subject}", "request_changes", f"draft:{draft_id}")
            return self._redirect("/")

        if action != "approve":
            return self._send(_page("<main><div class=card>bilinmeyen işlem</div></main>"),
                              HTTPStatus.BAD_REQUEST)

        # ----- approve -----
        targets: list[tuple[str, str]] = []
        if form.get("t_youtube"):
            targets.append(("youtube", self.cfg.youtube_channel_id or "UNCONFIGURED"))
        if form.get("t_instagram"):
            targets.append(("instagram", self.cfg.ig_user_id or "UNCONFIGURED"))
        if not targets:
            return self._send(self._draft_page(conn, sess, draft_id,
                                               "pick at least one target"),
                              HTTPStatus.BAD_REQUEST)
        if not d["video_sha256"]:
            return self._send(self._draft_page(
                conn, sess, draft_id,
                "this draft has no rendered video yet, so there is nothing to approve"),
                HTTPStatus.BAD_REQUEST)
        scope_row = conn.execute(
            "SELECT a.publish_scope, a.publish_scope_reason FROM drafts d "
            "JOIN assets a ON a.id=d.asset_id WHERE d.id=?", (draft_id,)).fetchone()
        if scope_row and scope_row["publish_scope"] != "PUBLISHABLE":
            db.audit(conn, f"owner:{subject}", "approve_refused_scope", f"draft:{draft_id}",
                     scope_row["publish_scope_reason"])
            return self._send(self._draft_page(
                conn, sess, draft_id,
                "publishing is blocked for this draft, so it cannot be approved for a "
                "platform: " + (scope_row["publish_scope_reason"] or
                                scope_row["publish_scope"])), HTTPStatus.BAD_REQUEST)
        unconfigured = [p for p, a in targets if a == "UNCONFIGURED"]
        if unconfigured:
            return self._send(self._draft_page(
                conn, sess, draft_id,
                "no account is connected for: " + ", ".join(unconfigured) +
                " - connect it first; nothing was approved"), HTTPStatus.BAD_REQUEST)

        m = conn.execute("SELECT * FROM draft_metadata WHERE draft_id=?",
                         (draft_id,)).fetchone()
        pkg = ap.Package(
            draft_id=draft_id, draft_version=d["version"],
            video_sha256=d["video_sha256"], audio_sha256=d["audio_sha256"],
            youtube_title=m["youtube_title"], youtube_description=m["youtube_description"],
            instagram_caption=m["instagram_caption"],
            hashtags=tuple(json.loads(m["hashtags"] or "[]")),
            targets=tuple(targets),
            publish_from=(form.get("publish_from") or None),
            publish_to=(form.get("publish_to") or None),
        )
        # Any earlier approval for this draft covered a different package.
        ap.invalidate_on_change(conn, draft_id, "superseded by a newer approval")
        approval_id = ap.approve(conn, pkg, subject=subject, session_id=sess["id"])
        intents = ap.ensure_intents(conn, approval_id, pkg, not_before=pkg.publish_from)
        conn.execute("UPDATE drafts SET status='QUEUED', updated_at=? WHERE id=?",
                     (utc_iso(), draft_id))
        db.audit(conn, f"owner:{subject}", "approve", f"draft:{draft_id}",
                 f"approval={approval_id} intents={intents} package={pkg.hash()[:16]}")
        return self._redirect("/")

    # ---------- media ----------
    def _serve_media(self, conn, draft_id: int):
        row = conn.execute("SELECT video_path FROM drafts WHERE id=?", (draft_id,)).fetchone()
        if not row or not row["video_path"]:
            return self._send(b"", HTTPStatus.NOT_FOUND, "application/octet-stream")
        path = Path(row["video_path"]).resolve()
        root = self.cfg.data_dir.resolve()
        if root not in path.parents or not path.is_file():
            # never serve a path outside the data directory, whatever the db says
            return self._send(b"", HTTPStatus.FORBIDDEN, "application/octet-stream")
        data = path.read_bytes()
        return self._send(data, HTTPStatus.OK, "video/mp4",
                          [("Accept-Ranges", "none")])


def serve(cfg: Config) -> int:
    if not cfg.panel_password_hash or not cfg.panel_session_secret:
        print("panel is not configured. Run: python3 -m gce.cli panel-set-password")
        return 2
    Handler.cfg = cfg
    Handler.db_path = cfg.db_path
    conn = db.open_db(cfg.db_path)
    games.seed(conn)
    conn.close()
    httpd = ThreadingHTTPServer((cfg.panel_host, cfg.panel_port), Handler)
    print(f"panel on http://{cfg.panel_host}:{cfg.panel_port}  (DRY_RUN={cfg.dry_run})")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
