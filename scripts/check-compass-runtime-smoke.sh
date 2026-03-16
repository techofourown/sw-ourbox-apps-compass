#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE_TAG="local/sw-ourbox-apps-compass-ourbox-compass:ci"
CONTAINER_NAME="ourbox-compass-runtime-smoke"
PORT="18081"
TMPDIR="$(mktemp -d)"
GUIDE_PDF="${TMPDIR}/external-guides/runtime-smoke-guide.pdf"

cleanup() {
  docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
  rm -rf "$TMPDIR"
}
trap cleanup EXIT

python3 - <<'PY' "$GUIDE_PDF"
from pathlib import Path
import sys

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

path = Path(sys.argv[1])
path.parent.mkdir(parents=True, exist_ok=True)
pdf = canvas.Canvas(str(path), pagesize=letter)
text = pdf.beginText(72, 740)
text.setLeading(18)
for line in [
    '301',
    'Community School Bond',
    'This measure would expand classrooms, improve school safety, and repair aging buildings.',
    '',
    '302',
    'Transit and Road Repair Measure',
    'This measure would expand bus service, repair local roads, and improve access to work and school.',
]:
    text.textLine(line)
pdf.drawText(text)
pdf.save()
PY

docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
docker run -d --rm \
  --name "$CONTAINER_NAME" \
  -e COMPASS_RUNTIME_MODE=heuristic \
  -e COMPASS_TTS_PROVIDER=mock \
  -p "127.0.0.1:${PORT}:8080" \
  "$IMAGE_TAG" >/dev/null

for _ in $(seq 1 90); do
  if curl -fsS "http://127.0.0.1:${PORT}/health" >"${TMPDIR}/health.json" 2>/dev/null; then
    break
  fi
  sleep 2
done

grep -q '"status":"ok"' "${TMPDIR}/health.json"

curl -fsS \
  -F "workspace_name=Runtime smoke" \
  -F "file=@${GUIDE_PDF};type=application/pdf" \
  "http://127.0.0.1:${PORT}/api/compass/workspaces/upload" > "${TMPDIR}/upload.json"

python3 - <<'PY' "http://127.0.0.1:${PORT}" "${TMPDIR}/upload.json"
from __future__ import annotations

import json
import sys
import urllib.request

base = sys.argv[1]
upload = json.loads(open(sys.argv[2], 'r', encoding='utf-8').read())
workspace_id = upload['workspace']['workspace_id']
assert upload['conversation']['current_node']['phase'] == 'rapport'


def post_json(path: str, payload: dict[str, str]) -> dict:
    req = urllib.request.Request(
        base + path,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
    )
    with urllib.request.urlopen(req, timeout=180) as response:
        return json.loads(response.read().decode('utf-8'))


state = post_json(
    f'/api/compass/workspaces/{workspace_id}/conversation/turns',
    {'text': 'I live near schools and use the bus often.'},
)
assert state['transcript'][-1]['role'] == 'assistant'
state = post_json(
    f'/api/compass/workspaces/{workspace_id}/conversation/turns',
    {'text': 'Safety, school funding, and bus access matter most to me.'},
)
assert state['current_node']['phase'] == 'packet'

while state['current_node']['phase'] == 'packet':
    state = post_json(
        f'/api/compass/workspaces/{workspace_id}/conversation/turns',
        {'text': 'I support it. It is very important to me, about an 8, and it is not a red line.'},
    )

assert state['current_node']['phase'] == 'review'
state = post_json(
    f'/api/compass/workspaces/{workspace_id}/conversation/turns',
    {'text': 'Please also factor in disability access and climate resilience.'},
)
assert state['current_node']['phase'] == 'report'
state = post_json(
    f'/api/compass/workspaces/{workspace_id}/conversation/turns',
    {'text': 'yes, make it'},
)
assert state['session']['completed'] is True

assistant_turn_id = next(
    turn['id']
    for turn in reversed(state['transcript'])
    if turn['role'] == 'assistant'
)
synth = post_json(
    f'/api/compass/workspaces/{workspace_id}/speech/synthesize',
    {
        'text': 'Runtime smoke complete.',
        'assistant_turn_id': assistant_turn_id,
        'stem_hint': 'runtime-smoke',
    },
)
assert synth['filename'].endswith('.wav')

with urllib.request.urlopen(base + f'/api/compass/workspaces/{workspace_id}/summary', timeout=180) as response:
    summary = json.loads(response.read().decode('utf-8'))
assert any(item['name'].endswith('.pdf') for item in summary['exports'])
assert any(item['name'].endswith('.wav') for item in summary['media'])
print('runtime smoke ok')
PY

printf '[%s] compass runtime smoke passed\n' "$(date -Is)"
