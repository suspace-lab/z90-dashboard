#!/usr/bin/env bash
set -euo pipefail

ADB="${ADB:-}"

if [[ -z "${ADB}" && -n "${ANDROID_HOME:-}" ]]; then
  ADB="${ANDROID_HOME}/platform-tools/adb"
fi

if [[ -z "${ADB}" || ! -x "${ADB}" ]]; then
  ADB="$(command -v adb || true)"
fi

if [[ -z "${ADB}" || ! -x "${ADB}" ]]; then
  echo "[android] adb not found; install Android platform-tools or set ADB" >&2
  exit 1
fi

echo "[android] adb: ${ADB}"
"${ADB}" version
echo
"${ADB}" devices -l
