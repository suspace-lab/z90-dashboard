#!/usr/bin/env bash
set -euo pipefail

IMAGE="ghcr.io/home-assistant/home-assistant:stable"
MAX_RETRIES="${MAX_RETRIES:-5}"
SLEEP_SECONDS="${SLEEP_SECONDS:-5}"

if ! [[ "$MAX_RETRIES" =~ ^[0-9]+$ ]] || [ "$MAX_RETRIES" -lt 1 ]; then
  echo "[pull-ha] MAX_RETRIES must be a positive integer." >&2
  exit 2
fi

echo "[pull-ha] Pulling ${IMAGE}"
echo "[pull-ha] Max retries: ${MAX_RETRIES}; sleep after failure: ${SLEEP_SECONDS}s"

for attempt in $(seq 1 "$MAX_RETRIES"); do
  echo "[pull-ha] Attempt ${attempt}/${MAX_RETRIES}"
  if docker pull "$IMAGE"; then
    echo "[pull-ha] Pull succeeded."
    exit 0
  fi

  if [ "$attempt" -lt "$MAX_RETRIES" ]; then
    echo "[pull-ha] Pull failed. Retrying in ${SLEEP_SECONDS}s..."
    sleep "$SLEEP_SECONDS"
  fi
done

echo "[pull-ha] Pull failed after ${MAX_RETRIES} attempts." >&2
echo "[pull-ha] Check Docker Desktop network/proxy settings, then run this script again." >&2
exit 1
