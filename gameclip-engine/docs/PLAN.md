# Plan and recorded decisions

## Decisions

**D1 - Where the project lives.** The session's GitHub App cannot create
repositories (`gh api user/repos` → `Resource not accessible by integration`),
so a separate private repo was not possible. `suleymancloud/Shorts` is private,
practically empty (a README) and has exactly this scope, so the project sits in
its own `gameclip-engine/` directory inside it. Nothing else in that repo was
touched. If a separate repo is wanted later, `git subtree split` moves this
directory out with its history intact.

**D2 - Python + SQLite + ffmpeg, stdlib panel.** Python is already here, SQLite
needs no server, ffmpeg/ffprobe are installed. The panel uses
`http.server` rather than Flask/FastAPI so the runtime dependency list is
`scenedetect` + `opencv-python-headless` and nothing else. No Docker, Redis,
PostgreSQL, Kubernetes or n8n.

**D3 - No LLM at runtime.** Titles and captions come from templates over
verified database fields (`gce/metadata.py`). This is why the daily operation
does not depend on a paid API or on an open Claude chat. Claude is used for
development only, inside the existing subscription.

**D4 - Approval is a signature, not a flag.** `gce/approval.py` hashes the
package (video bytes, audio, both texts, hashtags, targets, window). Publishing
code must ask `covers(approval_id, package)` and gets a hard refusal otherwise.
This is what makes "edited after approval is not published with the old
approval" a property of the schema rather than a habit.

**D5 - Three independent rights axes.** Discovery, rights and acquisition are
separate columns with separate `UNKNOWN` defaults. The game publisher's policy
is a fourth, independent gate on the `games` table. A source is USABLE only when
all of them say yes. The default is `SOURCE_REVIEW_REQUIRED`.

**D6 - YouTube is a search surface only.** `gce/discovery/youtube_cc.py`
returns `file_url=None` and `acquisition_method="UNKNOWN"` by construction, so
the YouTube Data API can never become part of a download chain. A YouTube
candidate only becomes usable if a separately verified, permitted way to obtain
the file is recorded by hand.

**D7 - Fixtures are labelled.** The only video this repo has ever produced is a
synthetic `ffmpeg testsrc` clip inside the test suite. It tests the panel and
the approval path. It says nothing about clip-selection quality, and the test
file says so in its docstring.

## An honest word on the hard part

For Roblox, Brawl Stars and Mobile Legends, footage that is *fully* clear for
commercial editing and republication is rare, and an open licence from an
uploader does not fix it: the person who recorded the screen does not own the
game that is on it. Two routes actually work:

1. **Publisher fan-content policy.** Roblox, Supercell and Moonton each publish
   terms about using their game content. These are the real permission for this
   kind of channel, and they come with conditions. Each is recorded on the
   `games` row with its policy URL and a state, and all three start
   `UNVERIFIED`. They must be read and recorded before any footage of that game
   can pass.
2. **Footage whose recorder explicitly permits it**, with the permission stored
   as evidence, *plus* route 1 for the game itself.

Expect the first real scan to return few usable sources and many
`SOURCE_REVIEW_REQUIRED`. That is the system working, not failing. The gap will
not be filled with unpermitted material.

## Stages

- **1. Foundation** - done. Environment survey, repo, schema, taxonomy, config
  guards, docs, test suite.
- **2. Discovery** - code done; a real scan needs network access to
  `commons.wikimedia.org` and `archive.org`. Publisher policy verification is
  the gate that follows.
- **3. Acquisition, analysis, edit** - fetch with size/type/duration/integrity
  checks and hash dedupe; candidate segments from scene cuts, motion and audio
  energy; 9:16 render that keeps the playfield, not a blind centre crop;
  `edit_plan.json`, `metadata.json`, `qa_report.json`. Selection quality gets
  measured against real footage before any claim about it.
- **4. Metadata and panel** - panel done and tested. Remaining: wire the
  generator into draft creation.
- **5. Storage** - local adapter first; Drive behind the same interface, and not
  called "synced" until a real round trip has run.
- **6. Publishing** - YouTube resumable upload and the Instagram container flow,
  both behind the approval gate, both respecting `DRY_RUN`. Current free access,
  account requirements and quotas get verified against the platforms' own docs
  at implementation time.
- **7. Operation** - one render worker, a scheduler that honours the approved
  window and the daily caps, reconciliation for `PUBLISH_UNKNOWN`, and only
  metrics the APIs actually expose.
