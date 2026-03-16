from __future__ import annotations

from pathlib import Path
from typing import Any
import re

import fitz

from .artifact_store import ArtifactStore
from .config import Settings
from .conversation import ConversationEngine
from .runtime import HeuristicRuntime, ToolBus, ToolDefinition
from .speech import SpeechService
from . import reports


class CompassService:
    def __init__(self, store: ArtifactStore, settings: Settings) -> None:
        self.store = store
        self.settings = settings
        self.runtime = HeuristicRuntime()
        self.speech = SpeechService(store, settings)
        self.conversation = ConversationEngine(store, settings, report_generator=self.generate_fit_and_reports)

    def create_workspace(self, name: str, packet_source: str | None = None) -> str:
        return self.store.create_workspace(name, packet_source)

    def active_workspace_id(self) -> str | None:
        return self.store.get_active_workspace()

    def set_active_workspace(self, workspace_id: str) -> None:
        self.store.set_active_workspace(workspace_id)

    def clear_active_workspace(self) -> None:
        self.store.clear_active_workspace()

    def recent_workspaces(self, *, limit: int = 8) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for manifest in self.store.list_workspaces(limit=limit):
            workspace_id = str(manifest.get('workspace_id') or '')
            if not workspace_id:
                continue
            packet = self.store.latest(workspace_id, 'packet')
            session = self.store.latest(workspace_id, 'session')
            items.append(
                {
                    'workspace_id': workspace_id,
                    'name': manifest.get('name', workspace_id),
                    'created_at': manifest.get('created_at'),
                    'last_activity_at': manifest.get('last_activity_at') or manifest.get('created_at'),
                    'packet_title': manifest.get('packet_title') or (packet.metadata.get('packet_title') if packet else None),
                    'packet_filename': manifest.get('packet_filename') or (packet.metadata.get('filename') if packet else None),
                    'page_count': manifest.get('page_count') or (packet.metadata.get('page_count') if packet else None),
                    'completed': bool(session.metadata.get('completed')) if session else False,
                    'export_count': len(list(self.store.exports_dir(workspace_id).glob('*'))),
                }
            )
        return items

    def bootstrap(self) -> dict[str, Any]:
        workspace_id = self.active_workspace_id()
        return {
            'active_workspace_id': workspace_id,
            'active_workspace': self.snapshot(workspace_id) if workspace_id else None,
            'recent_workspaces': self.recent_workspaces(),
        }

    def ingest_pdf(self, workspace_id: str, pdf_path: Path) -> None:
        blob = self.store.copy_blob(workspace_id, pdf_path, 'primary-packet.pdf')
        doc = fitz.open(pdf_path)
        packet_title = doc.metadata.get('title') or pdf_path.stem.replace('_', ' ')
        self.store.write_artifact(
            workspace_id,
            'packet',
            'primary-packet',
            {
                'id': 'packet:primary',
                'origin_class': 'packet-derived',
                'packet_title': packet_title,
                'filename': pdf_path.name,
                'blob_path': str(blob.relative_to(self.store.workspace_dir(workspace_id))),
                'page_count': doc.page_count,
                'sha256': self.store.file_sha256(blob),
            },
            body=f"# {packet_title}\n\n- Source file: `{pdf_path.name}`\n- Pages: {doc.page_count}\n",
        )
        for idx in range(doc.page_count):
            page = doc.load_page(idx)
            n = idx + 1
            text = page.get_text('text').strip()
            self.store.write_artifact(
                workspace_id,
                'segment',
                f'page-{n:03d}',
                {
                    'id': f'segment:page-{n:03d}',
                    'origin_class': 'packet-derived',
                    'page_number': n,
                    'parents': ['packet:primary'],
                    'source_refs': ['packet:primary'],
                    'locator': {'page': n},
                    'excerpt': re.sub(r'\s+', ' ', text)[:240],
                },
                body=text,
            )
        self.store.update_manifest(
            workspace_id,
            packet_artifact_id='packet:primary',
            packet_title=packet_title,
            packet_filename=pdf_path.name,
            page_count=doc.page_count,
        )

    def _tool_bus(self, workspace_id: str) -> ToolBus:
        bus = ToolBus()
        store = self.store

        def record_contest(payload: dict[str, Any]) -> dict[str, Any]:
            artifact = store.write_artifact(
                workspace_id,
                'contest',
                payload['slug'],
                {
                    'id': 'contest:' + store.slugify(payload['slug'], 72),
                    'origin_class': 'system-derived',
                    'contest_name': payload['contest_name'],
                    'contest_kind': payload.get('contest_kind', 'candidate'),
                    'page': payload.get('page'),
                    'parents': payload.get('parents', ['packet:primary']),
                    'source_refs': payload.get('source_refs', []),
                    'summary': payload.get('summary', ''),
                },
                body=f"# {payload['contest_name']}\n\n{payload.get('summary', '')}\n",
            )
            return {'artifact_id': artifact.id}

        def record_option(payload: dict[str, Any]) -> dict[str, Any]:
            artifact = store.write_artifact(
                workspace_id,
                'option',
                payload['slug'],
                {
                    'id': 'option:' + store.slugify(payload['slug'], 72),
                    'origin_class': 'system-derived',
                    'contest_id': payload['contest_id'],
                    'option_name': payload['option_name'],
                    'option_kind': payload.get('option_kind', 'candidate'),
                    'page': payload.get('page'),
                    'parents': [payload['contest_id']] + payload.get('parents', []),
                    'source_refs': payload.get('source_refs', []),
                    'summary': payload.get('summary', ''),
                },
                body=f"# {payload['option_name']}\n\n{payload.get('summary', '')}\n",
            )
            return {'artifact_id': artifact.id}

        def record_issue(payload: dict[str, Any]) -> dict[str, Any]:
            artifact = store.write_artifact(
                workspace_id,
                'issue',
                payload['slug'],
                {
                    'id': 'issue:' + store.slugify(payload['slug'], 72),
                    'origin_class': 'system-derived',
                    'issue_label': payload['issue_label'],
                    'page': payload.get('page'),
                    'parents': payload.get('parents', ['packet:primary']),
                    'source_refs': payload.get('source_refs', []),
                    'summary': payload.get('summary', ''),
                },
                body=f"# {payload['issue_label']}\n\n{payload.get('summary', '')}\n",
            )
            return {'artifact_id': artifact.id}

        def record_stance(payload: dict[str, Any]) -> dict[str, Any]:
            artifact = store.write_artifact(
                workspace_id,
                'stance',
                payload['slug'],
                {
                    'id': 'stance:' + store.slugify(payload['slug'], 72),
                    'origin_class': 'system-derived',
                    'option_id': payload['option_id'],
                    'issue_label': payload['issue_label'],
                    'position': payload['position'],
                    'evidence_state': payload.get('evidence_state', 'packet-supported'),
                    'source_class': payload.get('source_class', 'packet-derived'),
                    'parents': payload.get('parents', [payload['option_id']]),
                    'source_refs': payload.get('source_refs', []),
                },
                body=f"# {payload['issue_label']}\n\n{payload['position']}\n",
            )
            return {'artifact_id': artifact.id}

        def record_stage_summary(payload: dict[str, Any]) -> dict[str, Any]:
            artifact = store.write_artifact(
                workspace_id,
                'stage-summary',
                payload['slug'],
                {
                    'id': 'stage-summary:' + store.slugify(payload['slug'], 72),
                    'origin_class': 'system-derived',
                    'stage_name': payload['stage_name'],
                    'parents': payload.get('parents', []),
                    'source_refs': payload.get('source_refs', []),
                    'summary': payload['summary'],
                },
                body=f"# {payload['stage_name']}\n\n{payload['summary']}\n",
            )
            return {'artifact_id': artifact.id}

        def record_fit(payload: dict[str, Any]) -> dict[str, Any]:
            artifact = store.write_artifact(
                workspace_id,
                'fit',
                payload['slug'],
                {
                    'id': 'fit:' + store.slugify(payload['slug'], 72),
                    'origin_class': 'system-derived',
                    'contest_id': payload['contest_id'],
                    'option_id': payload['option_id'],
                    'score': payload['score'],
                    'disqualified': payload['disqualified'],
                    'rows': payload.get('rows', []),
                    'parents': payload.get('parents', []),
                    'source_refs': payload.get('source_refs', []),
                    'summary': payload['summary'],
                },
                body='# Fit\n\n'
                + payload['summary']
                + '\n\n'
                + '\n'.join(f"- **{row['issue_label']}** — {row['alignment']}: {row['position']}" for row in payload.get('rows', [])),
            )
            return {'artifact_id': artifact.id}

        def record_comparison(payload: dict[str, Any]) -> dict[str, Any]:
            artifact = store.write_artifact(
                workspace_id,
                'comparison',
                payload['slug'],
                {
                    'id': 'comparison:' + store.slugify(payload['slug'], 72),
                    'origin_class': 'system-derived',
                    'contest_id': payload['contest_id'],
                    'rows': payload.get('rows', []),
                    'parents': payload.get('parents', []),
                    'source_refs': payload.get('source_refs', []),
                    'summary': payload['summary'],
                },
                body='# Comparison\n\n'
                + payload['summary']
                + '\n\n'
                + '\n'.join(
                    f"- {row['option_name']}: score {row['score']:.1f}" + (' (red-line conflict)' if row.get('disqualified') else '')
                    for row in payload.get('rows', [])
                ),
            )
            return {'artifact_id': artifact.id}

        for name, description, handler in [
            ('record_contest', 'Create contest artifact', record_contest),
            ('record_option', 'Create option artifact', record_option),
            ('record_issue', 'Create issue artifact', record_issue),
            ('record_stance', 'Create stance artifact', record_stance),
            ('record_stage_summary', 'Create stage summary artifact', record_stage_summary),
            ('record_fit', 'Create fit artifact', record_fit),
            ('record_comparison', 'Create comparison artifact', record_comparison),
        ]:
            bus.register(ToolDefinition(name, description, {'type': 'object'}, handler))
        return bus

    def analyze(self, workspace_id: str) -> None:
        manifest = self.store.workspace_manifest(workspace_id)
        pages = [
            {'page_number': item.metadata['page_number'], 'text': item.body}
            for item in self.store.list_artifacts(workspace_id, 'segment')
        ]
        self.runtime.extract(
            manifest.get('packet_title', 'Voter guide'),
            manifest.get('packet_filename', 'packet.pdf'),
            pages,
            self._tool_bus(workspace_id),
        )
        self.store.write_artifact(
            workspace_id,
            'stage-summary',
            'conversation-backbone-ready',
            {
                'id': 'stage-summary:conversation-backbone-ready',
                'origin_class': 'system-derived',
                'stage_name': 'conversation-backbone-ready',
                'parents': [issue.id for issue in self.store.list_artifacts(workspace_id, 'issue')],
                'source_refs': ['packet:primary'],
                'summary': 'Packet-derived issues were extracted and are ready for conversation backbone construction.',
            },
            body='# Conversation backbone ready\n\nPacket-derived issues were extracted and are ready for conversation.\n',
        )

    def contest_graph(self, workspace_id: str) -> list[dict[str, Any]]:
        contests = self.store.list_artifacts(workspace_id, 'contest')
        options = self.store.list_artifacts(workspace_id, 'option')
        graph = []
        for contest in contests:
            graph.append(
                {
                    'id': contest.id,
                    'slug': contest.path.stem,
                    'name': contest.metadata.get('contest_name', contest.id),
                    'kind': contest.metadata.get('contest_kind', 'candidate'),
                    'source_refs': contest.metadata.get('source_refs', []),
                    'options': [
                        {
                            'id': option.id,
                            'slug': option.path.stem,
                            'name': option.metadata.get('option_name', option.id),
                            'source_refs': option.metadata.get('source_refs', []),
                        }
                        for option in options
                        if option.metadata.get('contest_id') == contest.id
                    ],
                }
            )
        return graph

    def generate_fit_and_reports(self, workspace_id: str) -> dict[str, Any]:
        profile = self.store.latest(workspace_id, 'profile')
        if not profile:
            raise ValueError('no active profile')
        contests = self.contest_graph(workspace_id)
        stances = [
            {
                'artifact_id': stance.id,
                'option_id': stance.metadata.get('option_id'),
                'issue_label': stance.metadata.get('issue_label'),
                'position': stance.metadata.get('position', stance.body),
                'evidence_state': stance.metadata.get('evidence_state', 'packet-supported'),
                'source_class': stance.metadata.get('source_class', 'packet-derived'),
                'source_refs': stance.metadata.get('source_refs', []),
            }
            for stance in self.store.list_artifacts(workspace_id, 'stance')
        ]
        result = self.runtime.fit(
            self.store.workspace_manifest(workspace_id).get('name', workspace_id),
            contests,
            stances,
            {'artifact_id': profile.id, 'answers': profile.metadata.get('answers', [])},
            self._tool_bus(workspace_id),
        )
        payload = self.snapshot(workspace_id)
        exports = reports.generate_exports(self.store, workspace_id, payload)
        result.update(exports)
        return result

    def start_conversation(self, workspace_id: str) -> dict[str, Any]:
        return self.conversation.start(workspace_id)

    def conversation_state(self, workspace_id: str) -> dict[str, Any]:
        return self.conversation.state(workspace_id)

    def submit_turn(self, workspace_id: str, text: str) -> dict[str, Any]:
        return self.conversation.submit_turn(workspace_id, text)

    def synthesize_speech(self, workspace_id: str, text: str, *, assistant_turn_id: str | None = None, stem_hint: str | None = None) -> dict[str, Any]:
        result = self.speech.synthesize(workspace_id, text, assistant_turn_id=assistant_turn_id, stem_hint=stem_hint)
        if assistant_turn_id:
            assistant_turn = self.store.find(workspace_id, assistant_turn_id)
            if assistant_turn:
                metadata = dict(assistant_turn.metadata)
                metadata['audio_url'] = result['url']
                self.store.write_artifact(workspace_id, 'turn', assistant_turn.path.stem, metadata, assistant_turn.body)
        return result

    def snapshot(self, workspace_id: str) -> dict[str, Any]:
        packet = self.store.latest(workspace_id, 'packet')
        issues = [
            {
                'id': issue.id,
                'label': issue.metadata.get('issue_label', issue.id),
                'summary': issue.metadata.get('summary', ''),
                'source_refs': issue.metadata.get('source_refs', []),
            }
            for issue in self.store.list_artifacts(workspace_id, 'issue')
        ]
        notes = [
            {
                'id': note.id,
                'label': note.metadata.get('label', note.id),
                'text': note.metadata.get('text', note.body),
                'evidence_state': note.metadata.get('evidence_state', 'user-asserted-unverified'),
                'source_refs': note.metadata.get('source_refs', []),
            }
            for note in self.store.list_artifacts(workspace_id, 'note')
        ]
        profile = self.store.latest(workspace_id, 'profile')
        fits = [
            {
                'id': fit.id,
                'contest_id': fit.metadata.get('contest_id'),
                'option_id': fit.metadata.get('option_id'),
                'score': fit.metadata.get('score', 0),
                'disqualified': fit.metadata.get('disqualified', False),
                'summary': fit.metadata.get('summary', ''),
                'rows': fit.metadata.get('rows', []),
                'parents': fit.metadata.get('parents', []),
                'source_refs': fit.metadata.get('source_refs', []),
            }
            for fit in self.store.list_artifacts(workspace_id, 'fit')
        ]
        comparisons = [
            {
                'id': comparison.id,
                'contest_id': comparison.metadata.get('contest_id'),
                'rows': comparison.metadata.get('rows', []),
                'summary': comparison.metadata.get('summary', ''),
            }
            for comparison in self.store.list_artifacts(workspace_id, 'comparison')
        ]
        questions = [
            {
                'id': node['node_id'],
                'label': node['label'],
                'prompt': node['prompt'],
                'phase': node['phase'],
                'source_refs': node.get('source_refs', []),
            }
            for node in self.conversation.list_nodes(workspace_id)
        ]
        return {
            'workspace': self.store.workspace_manifest(workspace_id),
            'packet': packet.metadata if packet else None,
            'contests': self.contest_graph(workspace_id),
            'issues': issues,
            'questions': questions,
            'notes': notes,
            'profile': profile.metadata if profile else None,
            'fits': fits,
            'comparisons': comparisons,
            'exports': [
                {'name': path.name, 'url': f'/api/compass/workspaces/{workspace_id}/exports/{path.name}'}
                for path in sorted(self.store.exports_dir(workspace_id).glob('*'))
            ],
            'media': [
                {'name': path.name, 'url': f'/api/compass/workspaces/{workspace_id}/media/{path.name}'}
                for path in sorted(self.store.media_dir(workspace_id).glob('*'))
            ],
            'artifact_summary': self.store.summarize(workspace_id),
            'conversation': self.conversation.state(workspace_id) if self.store.latest(workspace_id, 'session') else None,
        }

    def create_from_pdf(self, pdf_path: Path, workspace_name: str | None = None) -> dict[str, Any]:
        workspace_name = workspace_name or pdf_path.stem.replace('_', ' ')
        workspace_id = self.create_workspace(workspace_name, str(pdf_path))
        self.ingest_pdf(workspace_id, pdf_path)
        self.analyze(workspace_id)
        self.start_conversation(workspace_id)
        self.set_active_workspace(workspace_id)
        return self.snapshot(workspace_id)
