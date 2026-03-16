#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

python3 - <<'PY' "$ROOT"
from __future__ import annotations

import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
manifest_path = root / 'apps-manifest.json'

if not manifest_path.exists():
    raise SystemExit(f'missing apps-manifest.json: {manifest_path}')

manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
if manifest.get('schema') != 1:
    raise SystemExit('apps-manifest.json must declare schema=1')
if manifest.get('kind') != 'ourbox-apps-collection':
    raise SystemExit('apps-manifest.json must declare kind=ourbox-apps-collection')

apps = manifest.get('apps')
if not isinstance(apps, list) or len(apps) != 1:
    raise SystemExit('apps-manifest.json must declare exactly one app entry for Compass')

app = apps[0]
if app.get('app_id') != 'ourbox-compass':
    raise SystemExit("apps-manifest.json app_id must be 'ourbox-compass'")

required_paths = [
    'apps/ourbox-compass/Dockerfile',
    'apps/ourbox-compass/entrypoint.sh',
    'apps/ourbox-compass/MODEL.md',
    'apps/ourbox-compass/app/main.py',
    'apps/ourbox-compass/app/conversation.py',
    'apps/ourbox-compass/app/speech.py',
    'apps/ourbox-compass/ui/index.html',
    'apps/ourbox-compass/ui/app.js',
    'apps/ourbox-compass/ui/styles.css',
    'prompts/agent-system-template.md',
    'schemas/question-node.example.json',
    'schemas/progress-payload.example.json',
    'schemas/conversation-tool-contract.json',
    'scripts/run_verification.py',
]
missing = [rel for rel in required_paths if not (root / rel).exists()]
if missing:
    raise SystemExit('missing required repo paths:\n- ' + '\n- '.join(missing))

bundled_guides = root / 'verification' / 'fixtures' / 'voter_guides'
if bundled_guides.exists():
    raise SystemExit(f'bundled official guide fixtures must not exist: {bundled_guides}')

print('apps manifest validation passed')
PY

printf '[%s] apps manifest validation passed\n' "$(date -Is)"
