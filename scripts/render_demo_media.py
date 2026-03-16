#!/usr/bin/env python3
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = ROOT / 'apps' / 'ourbox-compass'
sys.path.insert(0, str(APP_ROOT))

from app.artifact_store import ArtifactStore
from app.media import render_demo_media


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-root', required=True)
    parser.add_argument('--workspace-id', required=True)
    parser.add_argument('--snapshot-json', required=True)
    args = parser.parse_args()
    store = ArtifactStore(Path(args.data_root))
    snapshot = json.loads(Path(args.snapshot_json).read_text(encoding='utf-8'))
    output = render_demo_media(store, args.workspace_id, snapshot)
    print(output)
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
