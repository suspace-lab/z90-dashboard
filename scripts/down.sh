#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-}"

case "$MODE" in
  "")
    docker compose down
    ;;
  host)
    docker compose -f compose.host.yaml down
    ;;
  *)
    echo "Usage: $0 [host]" >&2
    exit 2
    ;;
esac
