# Setup

## What the machine needs

- Python 3.11+ (developed on 3.13)
- `ffmpeg` and `ffprobe` on PATH
- about 10 GB free disk for working files
- no server, no container, no database daemon

```bash
sudo apt install ffmpeg          # Debian/Ubuntu
brew install ffmpeg              # macOS
winget install Gyan.FFmpeg       # Windows
```

## Install

```bash
cd gameclip-engine
python3 -m pip install -r requirements.txt
cp .env.example .env
python3 -m gce.cli doctor
```

`doctor` prints the ceilings, whether the approval gate is active, whether
ffmpeg is present, and whether any paid LLM key variable is set. It prints
variable **names** only, never a value.

## Panel password

```bash
python3 -m gce.cli panel-set-password
```

It prints a `PANEL_PASSWORD_HASH` (scrypt) and a `PANEL_SESSION_SECRET` once.
Put both in `.env`. The password itself is never stored.

```bash
python3 -m gce.cli panel     # http://127.0.0.1:8765
```

## Reaching the panel from a phone

The panel binds to `127.0.0.1` by default, which means this computer only.

- **Same home network:** set `PANEL_HOST=0.0.0.0` and open
  `http://<computer-lan-ip>:8765`. Only do this on a network you trust: the
  panel is HTTP, so the password crosses the LAN in clear text.
- **Away from home:** use a VPN or remote access you already pay nothing for.
  Do **not** buy a tunnel or hosting service for this.

## This runs on your computer, and only while it is on

There is no server. Scans, renders and scheduled publishing run as local
processes. **If the computer is off, asleep, or has no network, none of it
happens.** Nothing is lost - every state is in SQLite - but a publish window
that passes while the machine is asleep is simply missed.

When the machine comes back, the scheduler does **not** fire everything it
missed at once: it respects the approved window and the daily caps, and anything
outside its window stays unpublished until you say otherwise.

Scheduling uses the operating system's own scheduler (`cron`, `launchd`, or Task
Scheduler). Setting it up comes with stage 7; see `docs/RUNBOOK.md`.

## Free quotas

- **YouTube Data API v3** - 10,000 units/day, no card. A key is only needed for
  `ENABLE_YOUTUBE_CC_DISCOVERY=true`. Search only; never a download path.
- **Wikimedia Commons / archive.org** - no key, courteous rate only.
- When a quota is spent, the scan stops and waits for the next day. There is no
  paid tier to fall back to and no code path that would reach one.
