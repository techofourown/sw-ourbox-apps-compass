from __future__ import annotations
from pathlib import Path
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from collections import defaultdict
import hashlib
import json
import re
import shutil
import yaml

@dataclass
class ArtifactRecord:
    id: str
    type: str
    path: Path
    metadata: dict[str, Any]
    body: str

class ArtifactStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.workspaces_root = self.root / 'workspaces'
        self.active_workspace_path = self.root / 'active-workspace.json'
        self.workspaces_root.mkdir(parents=True, exist_ok=True)

    def now(self) -> str:
        return datetime.now(timezone.utc).isoformat(timespec='microseconds').replace('+00:00', 'Z')

    def slugify(self, value: str, limit: int = 80) -> str:
        value = re.sub(r'[^a-zA-Z0-9]+', '-', str(value).strip()).strip('-').lower()
        return (value or 'item')[:limit]

    def workspace_dir(self, workspace_id: str) -> Path:
        return self.workspaces_root / workspace_id

    def create_workspace(self, name: str, packet_source: str | None = None) -> str:
        created_at = self.now()
        stamp = self.now().replace(':', '').replace('-', '').replace('.', '').lower()
        workspace_id = f"ws-{self.slugify(name, 32)}-{stamp}"
        wdir = self.workspace_dir(workspace_id)
        for child in ['artifacts', 'blobs', 'exports', 'media']:
            (wdir / child).mkdir(parents=True, exist_ok=True)
        (wdir / 'workspace.json').write_text(
            json.dumps(
                {
                    'workspace_id': workspace_id,
                    'name': name,
                    'created_at': created_at,
                    'last_activity_at': created_at,
                    'packet_source': packet_source,
                },
                indent=2,
            ) + '\n',
            encoding='utf-8',
        )
        return workspace_id

    def artifact_dir(self, workspace_id: str, artifact_type: str) -> Path:
        d = self.workspace_dir(workspace_id) / 'artifacts' / artifact_type
        d.mkdir(parents=True, exist_ok=True)
        return d

    def exports_dir(self, workspace_id: str) -> Path:
        d = self.workspace_dir(workspace_id) / 'exports'
        d.mkdir(parents=True, exist_ok=True)
        return d

    def media_dir(self, workspace_id: str) -> Path:
        d = self.workspace_dir(workspace_id) / 'media'
        d.mkdir(parents=True, exist_ok=True)
        return d

    def copy_blob(self, workspace_id: str, source: Path, dest_name: str) -> Path:
        target = self.workspace_dir(workspace_id) / 'blobs' / dest_name
        shutil.copy2(source, target)
        return target

    def write_artifact(self, workspace_id: str, artifact_type: str, slug: str, metadata: dict[str, Any], body: str = '') -> ArtifactRecord:
        metadata = dict(metadata)
        metadata.setdefault('type', artifact_type)
        metadata.setdefault('created_at', self.now())
        metadata.setdefault('parents', [])
        metadata.setdefault('source_refs', [])
        filename = self.slugify(slug) + '.md'
        target = self.artifact_dir(workspace_id, artifact_type) / filename
        target.write_text('---\n' + yaml.safe_dump(metadata, sort_keys=False, allow_unicode=True) + '---\n\n' + body.strip() + '\n', encoding='utf-8')
        self.update_manifest(workspace_id, last_activity_at=metadata['created_at'])
        return ArtifactRecord(metadata['id'], artifact_type, target, metadata, body.strip())

    def read_artifact(self, path: Path) -> ArtifactRecord:
        raw = path.read_text(encoding='utf-8')
        if not raw.startswith('---\n'):
            return ArtifactRecord(path.stem, path.parent.name, path, {}, raw)
        _, rest = raw.split('---\n', 1)
        front, body = rest.split('---\n', 1)
        meta = yaml.safe_load(front) or {}
        return ArtifactRecord(meta.get('id', path.stem), meta.get('type', path.parent.name), path, meta, body.strip())

    def list_artifacts(self, workspace_id: str, artifact_type: str | None = None) -> list[ArtifactRecord]:
        base = self.workspace_dir(workspace_id) / 'artifacts'
        if artifact_type:
            paths = sorted((base / artifact_type).glob('*.md')) if (base / artifact_type).exists() else []
        else:
            paths = sorted(base.glob('*/*.md'))
        return [self.read_artifact(p) for p in paths]

    def latest(self, workspace_id: str, artifact_type: str) -> ArtifactRecord | None:
        items = self.list_artifacts(workspace_id, artifact_type)
        return items[-1] if items else None

    def find(self, workspace_id: str, artifact_id: str) -> ArtifactRecord | None:
        for item in self.list_artifacts(workspace_id):
            if item.id == artifact_id:
                return item
        return None

    def transitive_provenance(self, workspace_id: str, artifact_id: str) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        stack = [artifact_id]
        seen = set()
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            item = self.find(workspace_id, current)
            if not item:
                continue
            refs = [str(v) for v in item.metadata.get('parents', [])] + [str(v) for v in item.metadata.get('source_refs', [])]
            out[current] = refs
            for ref in refs:
                if ref not in seen and self.find(workspace_id, ref):
                    stack.append(ref)
        return out

    def workspace_manifest(self, workspace_id: str) -> dict[str, Any]:
        p = self.workspace_dir(workspace_id) / 'workspace.json'
        return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {'workspace_id': workspace_id}

    def update_manifest(self, workspace_id: str, **updates: Any) -> None:
        m = self.workspace_manifest(workspace_id)
        m.update(updates)
        (self.workspace_dir(workspace_id) / 'workspace.json').write_text(json.dumps(m, indent=2) + '\n', encoding='utf-8')

    def list_workspaces(self, *, include_archived: bool = False, limit: int | None = None) -> list[dict[str, Any]]:
        manifests = [
            json.loads(path.read_text(encoding='utf-8'))
            for path in self.workspaces_root.glob('*/workspace.json')
        ]
        if not include_archived:
            manifests = [manifest for manifest in manifests if not manifest.get('archived_at')]
        manifests.sort(
            key=lambda manifest: (
                str(manifest.get('last_activity_at') or manifest.get('created_at') or ''),
                str(manifest.get('workspace_id') or ''),
            ),
            reverse=True,
        )
        if limit is not None:
            return manifests[:limit]
        return manifests

    def latest_workspace_id(self) -> str | None:
        manifests = self.list_workspaces(limit=1)
        if not manifests:
            return None
        return str(manifests[0].get('workspace_id') or '') or None

    def _read_active_workspace_state(self) -> dict[str, Any]:
        if not self.active_workspace_path.exists():
            return {}
        return json.loads(self.active_workspace_path.read_text(encoding='utf-8'))

    def _write_active_workspace_state(self, active_workspace_id: str | None) -> None:
        self.active_workspace_path.write_text(
            json.dumps(
                {
                    'active_workspace_id': active_workspace_id,
                    'updated_at': self.now(),
                },
                indent=2,
            ) + '\n',
            encoding='utf-8',
        )

    def get_active_workspace(self) -> str | None:
        if self.active_workspace_path.exists():
            state = self._read_active_workspace_state()
            workspace_id = str(state.get('active_workspace_id') or '').strip()
            if not workspace_id:
                return None
            if self.workspace_dir(workspace_id).exists():
                return workspace_id
            self.clear_active_workspace()
            return None
        latest = self.latest_workspace_id()
        if latest:
            self.set_active_workspace(latest)
            return latest
        return None

    def set_active_workspace(self, workspace_id: str) -> None:
        if not self.workspace_dir(workspace_id).exists():
            raise FileNotFoundError(workspace_id)
        self._write_active_workspace_state(workspace_id)

    def clear_active_workspace(self) -> None:
        self._write_active_workspace_state(None)

    def file_sha256(self, path: Path) -> str:
        h = hashlib.sha256()
        with path.open('rb') as f:
            for chunk in iter(lambda: f.read(65536), b''):
                h.update(chunk)
        return h.hexdigest()

    def summarize(self, workspace_id: str) -> dict[str, Any]:
        counts = defaultdict(int)
        for item in self.list_artifacts(workspace_id):
            counts[item.type] += 1
        return {
            'workspace': self.workspace_manifest(workspace_id),
            'artifact_counts': dict(counts),
            'exports': [p.name for p in self.exports_dir(workspace_id).glob('*')],
            'media': [p.name for p in self.media_dir(workspace_id).glob('*')],
        }
