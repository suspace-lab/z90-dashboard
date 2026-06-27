#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APK="${1:-${APK:-}}"
OUT_DIR="${ROOT_DIR}/captures/patched-apk"

if [[ -z "${APK}" ]]; then
  echo "usage: $0 /path/to/352life.apk" >&2
  exit 2
fi

if [[ ! -f "${APK}" ]]; then
  echo "[apk-mitm] APK not found: ${APK}" >&2
  exit 2
fi

mkdir -p "${OUT_DIR}"

echo "[apk-mitm] input:  ${APK}"
echo "[apk-mitm] output: ${OUT_DIR}"

COMMAND=("${ROOT_DIR}/tools-node/node_modules/.bin/apk-mitm" "${APK}" --output "${OUT_DIR}")
if [[ -n "${APKTOOL_JAR:-}" ]]; then
  COMMAND+=(--apktool "${APKTOOL_JAR}")
fi

"${COMMAND[@]}"
