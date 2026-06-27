#!/usr/bin/env bash
set -euo pipefail

MODE="${1:-}"

case "$MODE" in
  "")
    docker compose up -d
    ;;
  host)
    docker compose -f compose.host.yaml up -d
    ;;
  *)
    echo "Usage: $0 [host]" >&2
    exit 2
    ;;
esac
