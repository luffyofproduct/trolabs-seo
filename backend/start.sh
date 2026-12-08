#!/usr/bin/env bash
# Container entrypoint: wire app state to the volume, start the three apps and
# Caddy, and exit if any of them dies so Fly restarts the machine.
set -euo pipefail

if [ -z "${BACKEND_TOKEN:-}" ]; then
  echo "BACKEND_TOKEN is not set; refusing to start an open backend." >&2
  exit 1
fi

# keyword-research reads SERPAPI_KEY, serp-score reads SERPAPI_API_KEY.
export SERPAPI_KEY="${SERPAPI_KEY:-${SERPAPI_API_KEY:-}}"
# emd-finder delegates keyword discovery to keyword-research.
export KEYWORD_RESEARCH_URL="http://127.0.0.1:7070"

# State the apps write next to their code lives on the /data volume.
mkdir -p /data/hf /data/serp-score /data/emd-finder/jobs
ln -sfn /data/serp-score /app/serp-score/data
rm -rf /app/emd-finder/jobs
ln -sfn /data/emd-finder/jobs /app/emd-finder/jobs
ln -sfn /data/emd-finder/msv_cache.json /app/emd-finder/.msv_cache.json
ln -sfn /data/emd-finder/ke_credits.json /app/emd-finder/.ke_credits.json

(cd /app/serp-score && exec /venv/serp-score/bin/serp-score-ui --port 8765) &
(cd /app/keyword-research && exec /venv/keyword-research/bin/uvicorn app:app --port 7070) &
(cd /app/emd-finder && exec /venv/emd-finder/bin/uvicorn app:app --port 6060) &
caddy run --config /etc/caddy/Caddyfile --adapter caddyfile &

wait -n
echo "A process exited; stopping the container." >&2
exit 1
