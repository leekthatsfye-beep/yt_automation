# AGENTS.md: instructions for Codex (and any coding agent) in yt_automation (fy3sht!)

This is the beat channel's automation: it turns audio beats into rendered videos, Shorts and thumbnails,
uploads them to YouTube, TikTok, Instagram and Airbit, and includes a web dashboard (`app/`: a FastAPI backend
and a Next.js frontend) and a Telegram bot. **Read `CLAUDE.md` for the full pipeline and the owner's standing
rules.** It is the detailed reference, and this file doesn't repeat it.

## Your role here
You are an assistant. The owner runs everything on their Mac, and you work in a cloud sandbox. Your job is
to diagnose failures, fix code, and do refactors and cleanup, returning a diff the owner reviews.
**You never upload, publish, post, schedule, delete or edit anything on YouTube, TikTok, Instagram,
Airbit or Telegram, and you never run scripts that would.**

## This repository is PUBLIC
Credentials leaked from it before (see `SECURITY_NOTICE.md`). So:
- Never write a token, key, password, chat ID, cookie or secret value into any file, test, comment or
  commit message. Read secrets from env vars or git-ignored files only.
- Never read, print or touch `token*.json`, `client_secret*.json`, `.jwt_secret`, `users.json`, `.env`,
  `*.key` or `*.pem`.
- If a failure log shows something that looks like a credential, don't repeat it in your reply.

## What exists in the sandbox, and what doesn't
Media and per-machine folders are git-ignored and **not** in the sandbox: `beats/`, `images/`, `brand/`,
`output/`, `metadata/`, `.venv*`. Neither are OAuth tokens. So you can't run a real render or upload here.
Work from the code, the error and the logs.

## Checks to run before handing back
```bash
python3 -m compileall -q -x '(node_modules|\.venv)' .   # every Python file still compiles
python3 -c "import app.backend.main"                     # backend imports
cd app/frontend && npx tsc --noEmit                       # frontend types
```
There's no test suite yet. When you fix a bug in pure logic (filename sanitizing, metadata and SEO text,
scheduling math), add a small `pytest` test under `tests/` for it. Frontend `eslint` already has many
existing errors: don't run it as a pass/fail gate, and don't mass-fix lint in an unrelated task.

## Rules
1. **Mac-specific paths are environmental.** `/Users/fyefye/...`, `/System/Library/Fonts/...` and `.venv_ml`
   exist only on the owner's Mac. A failure caused by them on the Mac is a real issue, but don't remove or
   rewrite them to "work" in the sandbox.
2. **Uploads are idempotent through logs.** `uploads_log.json` and `shorts_uploads_log.json` prevent
   duplicate uploads. Never change that logic in a way that could re-upload, and never reset or rewrite
   these files.
3. **YouTube quota.** Every API call costs quota and it resets at midnight Pacific. Don't add extra API calls
   to loops. A `quotaExceeded` error is environmental, not a bug.
4. **Brand rules from CLAUDE.md are locked:** the spin-logo frames are composited in Python from
   `brand/fy3_spin_frames_clean/` (never the `.webm`/`.mov` files), thumbnails get `brand/fy3_hp_stamp.png`
   bottom-center with no text, and portrait photos are scaled to fill and cropped (no blur bars). Use no
   third-party visual assets.
5. **`render.py` was deleted.** `render_lit.py` is the active renderer. `run_all.py` and `upload_youtube.py`
   are stubs. Leave `*.save` files alone.
6. Keep diffs small. Don't reformat or reorganize files you aren't otherwise changing, and don't add
   dependencies unless needed (list any you add in the right requirements file).

## When you are handed a failed job (`scripts/codex_assist.py`)
- First decide whether it's a **code bug** or **environmental**: an expired or revoked OAuth token
  (`invalid_grant`, `RefreshError`), `quotaExceeded`, a network outage, a missing local media file, a Mac
  path. For environmental failures, change nothing and reply with the diagnosis and the exact commands for
  the owner (for example `python reauth.py`).
- For a code bug, make the smallest fix, run the checks above, and explain the cause and the fix briefly.
