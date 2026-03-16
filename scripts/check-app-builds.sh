#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
command -v docker >/dev/null 2>&1 || { echo 'docker not found' >&2; exit 1; }
docker build -f "$ROOT/apps/ourbox-compass/Dockerfile" -t local/sw-ourbox-apps-compass-ourbox-compass:ci "$ROOT"
bash "$ROOT/scripts/check-compass-runtime-smoke.sh"
printf '[%s] app build smoke passed\n' "$(date -Is)"
