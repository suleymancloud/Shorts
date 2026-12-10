"""Command line entry point."""
from __future__ import annotations

import argparse
import secrets
import sys

from . import config, db, games, permissions, scan
from .timeutil import to_display


def _conn(cfg):
    conn = db.open_db(cfg.db_path)
    games.seed(conn)
    return conn


def cmd_doctor(cfg, args) -> int:
    import shutil
    print("GameClip Engine doctor")
    print(f"  db                 : {cfg.db_path}")
    print(f"  DRY_RUN            : {cfg.dry_run}")
    print(f"  approval gate      : {'ACTIVE' if cfg.approval_gate_active else 'OFF'}")
    print(f"  PAID_SERVICES      : {cfg.paid_services_enabled} (budget {cfg.paid_api_budget})")
    for tool in ("ffmpeg", "ffprobe"):
        print(f"  {tool:<19}: {shutil.which(tool) or 'MISSING - required'}")
    paid = config.detect_paid_llm_keys()
    print(f"  paid LLM key vars  : {', '.join(paid) if paid else 'none set (good)'}")
    for w in cfg.warnings:
        print(f"  WARNING: {w}")
    conn = _conn(cfg)
    stopped, why = db.is_stopped(conn)
    print(f"  stop switch        : {'ON - ' + (why or '') if stopped else 'off'}")
    print(f"  pending review     : {db.pending_review_count(conn)}/{cfg.max_pending_review}")
    print(f"  drafts today       : {db.drafts_created_today(conn)}/{cfg.max_drafts_per_day}")
    for p in ("wikimedia", "archiveorg", "youtube_cc"):
        print(f"  {p:<19}: {db.requests_today(conn, p)}/{cfg.max_search_requests_per_day}"
              f" requests used today")
    return 0


def cmd_scan(cfg, args) -> int:
    conn = _conn(cfg)
    report = scan.run(conn, cfg,
                      games=args.game or None,
                      providers=args.provider or None)
    print(report.to_json())
    t = report.totals
    print(f"\n-- summary -- requests={t['requests']} candidates={t['candidates']} "
          f"usable={t['usable']} pending={t['pending']} rejected={t['rejected']}")
    for p in report.providers:
        if p.blocked_reason:
            print(f"   {p.provider}: BLOCKED - {p.blocked_reason}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(report.to_json())
        print(f"   report written to {args.out}")
    return 0


def cmd_sources(cfg, args) -> int:
    conn = _conn(cfg)
    rows = conn.execute(
        "SELECT s.id,s.provider,s.status,s.license_code,s.acquisition_method,"
        "s.page_url,g.name AS game FROM sources s LEFT JOIN games g ON g.id=s.game_id "
        "ORDER BY s.id DESC LIMIT ?", (args.limit,)).fetchall()
    if not rows:
        print("no sources recorded yet")
        return 0
    for r in rows:
        print(f"[{r['id']:>4}] {r['status']:<24} {r['provider']:<11} "
              f"{(r['license_code'] or '-'):<13} {r['acquisition_method']:<14} "
              f"{r['game'] or '-'}  {r['page_url']}")
    return 0


def cmd_stop(cfg, args) -> int:
    conn = _conn(cfg)
    db.set_stopped(conn, True, args.reason)
    db.audit(conn, "owner", "stop_switch_on", detail=args.reason)
    print(f"stop switch ON: {args.reason}")
    return 0


def cmd_resume(cfg, args) -> int:
    conn = _conn(cfg)
    db.set_stopped(conn, False, None)
    db.audit(conn, "owner", "stop_switch_off")
    print("stop switch off")
    return 0


def cmd_panel_set_password(cfg, args) -> int:
    from .panel.auth import hash_password
    import getpass
    pw = getpass.getpass("new panel password: ")
    if len(pw) < 10:
        print("refused: use at least 10 characters", file=sys.stderr)
        return 2
    print("\nPut these two lines in your .env (the secret is shown once):\n")
    print(f"PANEL_PASSWORD_HASH={hash_password(pw)}")
    print(f"PANEL_SESSION_SECRET={secrets.token_urlsafe(32)}")
    return 0


def cmd_panel(cfg, args) -> int:
    from .panel.app import serve
    return serve(cfg)



def cmd_perm_new(cfg, args) -> int:
    conn = _conn(cfg)
    rid = permissions.draft_request(
        conn, creator=args.creator, game_slug=args.game,
        contact_route=args.route, contact_value=args.contact,
        channel_url=args.channel, discovered_via=args.via)
    db.audit(conn, "owner", "permission_draft", f"permission:{rid}", args.creator)
    print(f"permission request #{rid} drafted for {args.creator} ({args.game})")
    print("\nMessage to send:\n")
    print(permissions.render_message(conn, rid, args.owner))
    print(f"After you send it:  python3 -m gce.cli perm-sent {rid}")
    return 0


def cmd_perm_sent(cfg, args) -> int:
    conn = _conn(cfg)
    permissions.mark_sent(conn, args.id)
    db.audit(conn, "owner", "permission_sent", f"permission:{args.id}")
    print(f"#{args.id} marked SENT. Nothing is usable until a reply is recorded.")
    return 0


def cmd_perm_reply(cfg, args) -> int:
    conn = _conn(cfg)
    if args.refused:
        state = permissions.record_reply(conn, args.id, granted=False,
                                         evidence_url=args.evidence_url,
                                         evidence_note=args.note)
    else:
        grant = permissions.Grant(commercial_edit=args.edit, republish=args.republish,
                                  monetise=args.monetise,
                                  attribution_required=not args.no_attribution)
        state = permissions.record_reply(
            conn, args.id, granted=True, grant=grant,
            evidence_url=args.evidence_url, evidence_note=args.note,
            file_delivery=args.delivery, expires_at=args.expires)
    ok, why = permissions.usable_permission(conn, args.id)
    db.audit(conn, "owner", "permission_reply", f"permission:{args.id}", state)
    print(f"#{args.id} -> {state}; usable: {ok} ({why})")
    return 0


def cmd_perm_list(cfg, args) -> int:
    conn = _conn(cfg)
    rows = conn.execute(
        "SELECT p.id,p.creator,p.state,p.scope_commercial_edit,p.scope_republish,"
        "p.scope_monetise,g.name AS game FROM permission_requests p "
        "LEFT JOIN games g ON g.id=p.game_id ORDER BY p.id").fetchall()
    if not rows:
        print("no permission requests yet")
        return 0
    for r in rows:
        ok, why = permissions.usable_permission(conn, r["id"])
        scopes = "".join(c if r[k] else "-" for c, k in (
            ("E", "scope_commercial_edit"), ("R", "scope_republish"),
            ("M", "scope_monetise")))
        print(f"[{r['id']:>3}] {r['state']:<9} {scopes}  {r['creator'][:24]:<24} "
              f"{(r['game'] or '-')[:16]:<16} {'USABLE' if ok else why}")
    return 0


def main(argv: list[str] | None = None) -> int:
    cfg = config.load()
    ap = argparse.ArgumentParser(prog="gce", description="GameClip Engine")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor").set_defaults(fn=cmd_doctor)

    p = sub.add_parser("scan", help="real source discovery")
    p.add_argument("--game", action="append", help="game slug; repeatable")
    p.add_argument("--provider", action="append", help="wikimedia|archiveorg|youtube_cc")
    p.add_argument("--out", help="write the JSON report here")
    p.set_defaults(fn=cmd_scan)

    p = sub.add_parser("sources")
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(fn=cmd_sources)

    p = sub.add_parser("stop", help="halt all outbound work")
    p.add_argument("reason")
    p.set_defaults(fn=cmd_stop)
    sub.add_parser("resume").set_defaults(fn=cmd_resume)

    sub.add_parser("panel-set-password").set_defaults(fn=cmd_panel_set_password)
    sub.add_parser("panel").set_defaults(fn=cmd_panel)

    p = sub.add_parser("perm-new", help="draft a creator permission request")
    p.add_argument("creator")
    p.add_argument("--game", required=True, help="game slug")
    p.add_argument("--route", default="youtube_about",
                   help="youtube_about|ig_dm|email|other")
    p.add_argument("--contact")
    p.add_argument("--channel")
    p.add_argument("--via", help="which provider surfaced this creator")
    p.add_argument("--owner", default="the channel owner", help="your name for the message")
    p.set_defaults(fn=cmd_perm_new)

    p = sub.add_parser("perm-sent")
    p.add_argument("id", type=int)
    p.set_defaults(fn=cmd_perm_sent)

    p = sub.add_parser("perm-reply", help="record what the creator actually said")
    p.add_argument("id", type=int)
    p.add_argument("--refused", action="store_true")
    p.add_argument("--edit", action="store_true", help="granted: commercial editing")
    p.add_argument("--republish", action="store_true", help="granted: republishing")
    p.add_argument("--monetise", action="store_true", help="granted: monetisation")
    p.add_argument("--no-attribution", action="store_true")
    p.add_argument("--evidence-url")
    p.add_argument("--note", help="paste the reply text")
    p.add_argument("--delivery", help="how the file will be handed over")
    p.add_argument("--expires", help="UTC, if the permission is time limited")
    p.set_defaults(fn=cmd_perm_reply)

    sub.add_parser("perm-list").set_defaults(fn=cmd_perm_list)

    args = ap.parse_args(argv)
    return args.fn(cfg, args)


if __name__ == "__main__":
    raise SystemExit(main())
