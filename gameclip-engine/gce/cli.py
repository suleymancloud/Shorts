"""Command line entry point."""
from __future__ import annotations

import argparse
import secrets
import sys

from . import config, db, games, scan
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

    args = ap.parse_args(argv)
    return args.fn(cfg, args)


if __name__ == "__main__":
    raise SystemExit(main())
