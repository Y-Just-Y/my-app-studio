#!/usr/bin/env bash
# Explicit installation on the existing marked Civic host only.
set -euo pipefail
CIVIC_DATA_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
CIVIC_DATA_PROJECT=$(cd -- "$CIVIC_DATA_DIR/../../.." && pwd)
if [[ ${1:-} != --enable || $# -ne 1 || $EUID -ne 0 ]] || \
   [[ $(hostname) != newark-civic-pulse ]] || \
   [[ ! -f /etc/newark-civic-pulse-host ]] || \
   [[ $(cat /etc/newark-civic-pulse-host) != "$CIVIC_DATA_PROJECT" ]]; then
  echo "Run install.sh --enable as root on the marked Civic host." >&2
  exit 2
fi
if [[ -L $CIVIC_DATA_PROJECT/deploy/civic/.env.live-data ]]; then
  echo "Refusing symlinked worker configuration." >&2
  exit 2
fi
if [[ ! -e $CIVIC_DATA_PROJECT/deploy/civic/.env.live-data ]]; then
  install -m 0600 /dev/null "$CIVIC_DATA_PROJECT/deploy/civic/.env.live-data"
fi
install -m 0755 "$CIVIC_DATA_DIR/run.sh" "$CIVIC_DATA_DIR/run.sh.installed"
mv -- "$CIVIC_DATA_DIR/run.sh.installed" "$CIVIC_DATA_DIR/run.sh"
install -m 0644 "$CIVIC_DATA_DIR/civic-live-data.service" /etc/systemd/system/civic-live-data.service
install -m 0644 "$CIVIC_DATA_DIR/civic-live-data.timer" /etc/systemd/system/civic-live-data.timer
systemd-analyze verify /etc/systemd/system/civic-live-data.service /etc/systemd/system/civic-live-data.timer
systemctl daemon-reload
systemctl enable --now civic-live-data.timer
echo "Public-data timer enabled. Individual providers retain their own refresh intervals."
