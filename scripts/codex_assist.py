#!/usr/bin/env python3
"""Hand failed jobs to Codex Cloud so the fixing happens off this machine.

Codex Cloud tasks run on OpenAI's servers and count against the ChatGPT plan's Codex usage
(no API key, no extra bill). This script only *queues* the task; this machine does nothing more.

    python codex_assist.py run [--name NAME] -- <command> [args...]
        Runs the command exactly as before (same output, same exit code). If it fails, the last
        lines of its output (secrets redacted) go to a Codex Cloud task that diagnoses the failure
        and proposes a fix you review in Codex (chatgpt.com/codex) before anything lands.

    python codex_assist.py task "prompt"     queue any task by hand
    python codex_assist.py check             show whether hand-off is set up

Setup (once per machine):
    1. Install the Codex CLI and sign in with your ChatGPT account:  npm i -g @openai/codex  then  codex login
    2. Create a Codex Cloud environment for this repo at chatgpt.com/codex (Settings > Environments).
    3. Find its id with `codex cloud` (or the environment's URL) and save it in .codex/env_id
       (git-ignored), or set CODEX_ENV_ID.

Optional: CODEX_BRANCH (default "main"), CODEX_BIN (path to the CLI if it isn't found),
CODEX_ASSIST_OFF=1 to disable hand-off.

If the CLI or the environment id is missing, or Codex itself errors, the command still runs and its
exit code is passed through unchanged: hand-off can never break a pipeline. Each failing command is
handed off at most once per day, so a job that keeps failing doesn't burn plan usage.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / ".codex" / "state"
TAIL_LINES = 150
MAX_LOG_CHARS = 12_000

# Anything that looks like a credential is masked before the log leaves this machine.
_REDACT = [
    (re.compile(r"sk-[A-Za-z0-9_\-]{10,}"), "sk-***"),
    (re.compile(r"ya29\.[A-Za-z0-9_\-]+"), "ya29.***"),                       # Google access token
    (re.compile(r"1//[A-Za-z0-9_\-]{20,}"), "1//***"),                          # Google refresh token
    (re.compile(r"\b\d{8,10}:[A-Za-z0-9_\-]{30,}\b"), "***:***"),               # Telegram bot token
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AKIA***"),
    (re.compile(r"(?i)(bearer\s+)[^\s\"']+"), r"\1***"),
    (re.compile(r"(?i)((?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|"
                r"secret|password|passwd|token)[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]+"), r"\1***"),
]


def redact(text: str) -> str:
    for pat, repl in _REDACT:
        text = pat.sub(repl, text)
    return text


def env_id() -> str | None:
    if os.environ.get("CODEX_ENV_ID"):
        return os.environ["CODEX_ENV_ID"].strip()
    f = ROOT / ".codex" / "env_id"
    if f.exists():
        return f.read_text(encoding="utf-8").strip() or None
    return None


def codex_bin() -> str | None:
    """Find the CLI even under cron/launchd, whose PATH usually lacks Homebrew and npm folders."""
    if os.environ.get("CODEX_BIN"):
        return os.environ["CODEX_BIN"]
    found = shutil.which("codex")
    if found:
        return found
    home = Path.home()
    for d in ("/opt/homebrew/bin", "/usr/local/bin", home / ".npm-global/bin", home / ".local/bin",
              home / ".volta/bin", Path(os.environ.get("APPDATA", home)) / "npm"):
        hit = shutil.which("codex", path=str(d))
        if hit:
            return hit
    return None


def _log(msg: str) -> None:
    print(f"[codex-assist] {msg}", file=sys.stderr, flush=True)


def submit(prompt: str) -> bool:
    """Queue a Codex Cloud task. Returns True if Codex accepted it. Never raises."""
    if os.environ.get("CODEX_ASSIST_OFF") == "1":
        _log("CODEX_ASSIST_OFF=1, not handing off")
        return False
    exe, env = codex_bin(), env_id()
    if not exe:
        _log("Codex CLI not found on PATH (npm i -g @openai/codex, then codex login); not handing off")
        return False
    if not env:
        _log("no Codex environment id (.codex/env_id or CODEX_ENV_ID); not handing off")
        return False
    branch = os.environ.get("CODEX_BRANCH", "main")
    cmd = [exe, "cloud", "exec", "--env", env, "--branch", branch, prompt]
    try:
        # The CLI is a Node script: put its folder (where node usually lives too) first on PATH.
        child_env = dict(os.environ)
        child_env["PATH"] = os.pathsep.join([str(Path(exe).parent), child_env.get("PATH", "")])
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                           encoding="utf-8", errors="replace", env=child_env)
    except Exception as e:  # noqa: BLE001 - hand-off must never break the caller
        _log(f"Codex hand-off failed: {e}")
        return False
    out = (r.stdout + r.stderr).strip()
    if r.returncode != 0:
        _log(f"Codex hand-off failed (exit {r.returncode}): {out[-500:]}")
        return False
    _log(f"handed to Codex Cloud: {out[-500:] or 'queued'}")
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "handoffs.log").open("a", encoding="utf-8") as fh:
        fh.write(f"{dt.datetime.now().isoformat(timespec='seconds')}\t{out[-300:]!r}\n")
    return True


def _stamp(name: str) -> Path:
    key = hashlib.sha1(f"{name}|{dt.date.today().isoformat()}".encode()).hexdigest()[:16]
    return STATE / f"sent_{key}"


def _already_handed_off_today(name: str) -> bool:
    return _stamp(name).exists()


def _mark_handed_off(name: str) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    _stamp(name).write_text(name, encoding="utf-8")
    # Keep the folder small: drop stamps older than a week.
    cutoff = dt.datetime.now().timestamp() - 7 * 86400
    for old in STATE.glob("sent_*"):
        if old.stat().st_mtime < cutoff:
            old.unlink(missing_ok=True)


def failure_prompt(name: str, command: list[str], code: int, tail: str) -> str:
    return f"""A job in this repository failed on the owner's machine ({platform.system()}).

Job: {name}
Command: {redact(' '.join(command))}
Exit code: {code}

Last lines of its output (credentials redacted):
```
{tail}
```

Read AGENTS.md first and follow it.
1. Find the root cause in this repository's code.
2. If it is a code bug: make the smallest fix that solves it, run the checks AGENTS.md lists, and
   explain the cause and the fix in a few sentences.
3. If it is NOT a code bug (expired or revoked OAuth token, API quota used up, network or service outage,
   a file that only exists on the owner's machine, a machine-specific path): change no code. Reply with
   a short diagnosis and the exact steps the owner should take.
Never touch credentials or token files, and never upload, publish or call external services."""


def cmd_run(args: argparse.Namespace) -> int:
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        _log("nothing to run: use  run -- <command> [args...]")
        return 2
    name = args.name or " ".join(command)
    tail: collections.deque[str] = collections.deque(maxlen=TAIL_LINES)
    try:
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                cwd=os.getcwd())
    except OSError as e:
        _log(f"could not start {command[0]}: {e}")
        return 127
    assert proc.stdout is not None
    for raw in proc.stdout:
        sys.stdout.buffer.write(raw)
        sys.stdout.flush()
        tail.append(raw.decode("utf-8", errors="replace").rstrip("\n"))
    code = proc.wait()
    if code == 0:
        return 0
    if _already_handed_off_today(name):
        _log(f"'{name}' failed (exit {code}); already handed to Codex today, skipping")
        return code
    log = redact("\n".join(tail))[-MAX_LOG_CHARS:]
    if submit(failure_prompt(name, command, code, log)):
        _mark_handed_off(name)
    return code


def cmd_task(args: argparse.Namespace) -> int:
    return 0 if submit(args.prompt) else 1


def cmd_check(_: argparse.Namespace) -> int:
    exe, env = codex_bin(), env_id()
    print(f"repo:        {ROOT}")
    print(f"codex CLI:   {exe or 'NOT FOUND (npm i -g @openai/codex, then codex login)'}")
    print(f"environment: {env or 'NOT SET (.codex/env_id or CODEX_ENV_ID)'}")
    print(f"branch:      {os.environ.get('CODEX_BRANCH', 'main')}")
    print(f"disabled:    {os.environ.get('CODEX_ASSIST_OFF') == '1'}")
    return 0 if exe and env else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a command; hand failures to Codex Cloud")
    r.add_argument("--name", help="short job name (used in the task and for once-a-day dedupe)")
    r.add_argument("command", nargs=argparse.REMAINDER)
    r.set_defaults(fn=cmd_run)
    t = sub.add_parser("task", help="queue a Codex Cloud task by hand")
    t.add_argument("prompt")
    t.set_defaults(fn=cmd_task)
    c = sub.add_parser("check", help="show whether hand-off is set up")
    c.set_defaults(fn=cmd_check)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
