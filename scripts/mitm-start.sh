#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF_DIR="${ROOT_DIR}/captures/mitmproxy"

mkdir -p "${CONF_DIR}"

echo "[mitm] proxy listen: 0.0.0.0:8080"
echo "[mitm] web ui:       http://127.0.0.1:8081"
echo "[mitm] conf dir:     ${CONF_DIR}"
echo
echo "[mitm] phone proxy host should be this Mac's Wi-Fi IP, for example:"
ipconfig getifaddr en0 2>/dev/null || true
echo

exec mitmweb \
  --listen-host 0.0.0.0 \
  --listen-port 8080 \
  --web-host 127.0.0.1 \
  --web-port 8081 \
  --set "confdir=${CONF_DIR}"
