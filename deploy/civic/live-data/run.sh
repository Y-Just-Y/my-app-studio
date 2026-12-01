#!/usr/bin/env bash
# Run only the fixed public-data worker. OpenAI credentials are not passed.
set -euo pipefail
CIVIC_DATA_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
CIVIC_DATA_PROJECT=$(cd -- "$CIVIC_DATA_DIR/../../.." && pwd)
CIVIC_DATA_JOB=civic-live-data-refresh
CIVIC_DATA_ENV="$CIVIC_DATA_PROJECT/deploy/civic/.env.live-data"
if [[ -n ${DOCKER_HOST:-} || -n ${DOCKER_CONTEXT:-} ]] || \
   [[ $(hostname) != newark-civic-pulse ]] || \
   [[ ! -f /etc/newark-civic-pulse-host ]] || \
   [[ $(cat /etc/newark-civic-pulse-host) != "$CIVIC_DATA_PROJECT" ]] || \
   [[ $(docker context inspect --format '{{.Endpoints.docker.Host}}') != unix:///var/run/docker.sock ]]; then
  echo "Refusing a different host or Docker context." >&2
  exit 2
fi
if [[ ${1:-} == --cleanup ]]; then
  if [[ $(docker inspect --format '{{index .Config.Labels "org.newarkcivic.refresh"}}' "$CIVIC_DATA_JOB" 2>/dev/null || true) == public-data ]]; then
    docker container rm --force "$CIVIC_DATA_JOB" >/dev/null
  fi
  exit 0
fi
CIVIC_DATA_FLAGS=()
if [[ ${1:-} == --force && $# -eq 1 ]]; then
  CIVIC_DATA_FLAGS=(--force)
elif [[ $# -ne 0 ]]; then
  echo "Usage: run.sh [--force|--cleanup]" >&2
  exit 2
fi
if [[ -L $CIVIC_DATA_ENV || ! -f $CIVIC_DATA_ENV ]] || \
   [[ $(stat -c '%u:%a' "$CIVIC_DATA_ENV") != 0:600 ]]; then
  echo "The dedicated Census configuration must be a root-owned private file." >&2
  exit 2
fi
# This file may contain a Census key only; never reuse the application .env.
if ! python3 - "$CIVIC_DATA_ENV" <<'PY'
from pathlib import Path
import re,sys
for line in Path(sys.argv[1]).read_text().splitlines():
    if line.strip() and not re.fullmatch(r'CENSUS_API_KEY=[A-Za-z0-9]{16,256}',line):
        raise SystemExit(1)
PY
then
  echo "The public-data worker configuration contains an unexpected setting." >&2
  exit 2
fi
CIVIC_DATA_IMAGE=$(docker inspect --format '{{.Image}}' civic-pulse-app-1)
CIVIC_DATA_VOLUME=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/app/runtime"}}{{.Name}}{{end}}{{end}}' civic-pulse-app-1)
if [[ ! $CIVIC_DATA_IMAGE =~ ^sha256:[0-9a-f]{64}$ ]] || \
   [[ $CIVIC_DATA_VOLUME != civic-pulse_runtime ]] || \
   [[ $(docker inspect --format '{{.State.Running}}' civic-pulse-app-1) != true ]]; then
  echo "The expected Civic application is not running." >&2
  exit 2
fi
docker run --rm --name "$CIVIC_DATA_JOB" \
  --label org.newarkcivic.refresh=public-data \
  --network bridge --user 10001:10001 --read-only --cap-drop ALL \
  --security-opt no-new-privileges --memory 192m --cpus 0.35 --pids-limit 64 \
  --mount "type=volume,source=$CIVIC_DATA_VOLUME,target=/app/runtime" \
  --tmpfs /tmp:rw,noexec,nosuid,size=16m \
  --env-file "$CIVIC_DATA_ENV" --env CIVIC_LIVE_SCHEDULE=enabled --entrypoint python \
  "$CIVIC_DATA_IMAGE" /app/civic_live_refresh.py \
  --database /app/runtime/civic.sqlite3 "${CIVIC_DATA_FLAGS[@]}"
