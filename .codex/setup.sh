#!/usr/bin/env bash
# Codex Cloud environment setup for yt_automation.
# In chatgpt.com/codex > Settings > Environments > (this repo) > Setup script, enter:
#     bash .codex/setup.sh
# Runs once when Codex builds the task container (with internet). Agent time afterwards is offline.
set -uo pipefail

if ! command -v ffmpeg >/dev/null 2>&1; then
  (apt-get update -qq && apt-get install -y -qq ffmpeg) || sudo apt-get install -y -qq ffmpeg || \
    echo "ffmpeg not installed"
fi

python3 -m pip install --upgrade -q pip
# Render pipeline + web-app backend. The backend also imports packages that requirements-docker.txt
# does not list yet (slowapi, bcrypt, python-jose, imagehash, pyflp), so they are installed here too.
python3 -m pip install -q -r requirements.txt -r requirements-docker.txt \
  slowapi bcrypt "python-jose[cryptography]" imagehash pyflp

if [ -f app/frontend/package.json ]; then
  (cd app/frontend && npm install --no-audit --no-fund --silent) || echo "frontend npm install failed"
fi

# Checks are informational: a failing check must not break the environment (fixing it is the job).
python3 -m compileall -q -x '(node_modules|\.venv)' . >/dev/null && echo "python: compiles"
python3 -c "import app.backend.main" && echo "backend: imports"
(cd app/frontend && npx tsc --noEmit) && echo "frontend: types ok"
exit 0
