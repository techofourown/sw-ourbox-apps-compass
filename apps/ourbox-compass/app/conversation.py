from __future__ import annotations

from pathlib import Path
from typing import Any, Callable
from urllib import error as urlerror
from urllib import request as urlrequest
import json
import re

from .artifact_store import ArtifactStore, ArtifactRecord
from .config import Settings

PHASES: list[tuple[str, str]] = [
    ('rapport', 'Rapport'),
    ('packet', 'Packet priorities'),
    ('review', 'Final review'),
    ('report', 'Report gate'),
]

REPORT_CONFIRM_WORDS = {'yes', 'yes, make it', 'go ahead', 'ready', 'yes make it'}
REPORT_DEFER_WORDS = {'not yet', 'wait', 'hold on', 'i want to change something', 'change something'}
SUPPORT_WORDS = {'support', 'yes', 'favor', 'favour', 'for', 'agree', 'protect', 'expand', 'increase', 'keep'}
OPPOSE_WORDS = {'oppose', 'no', 'against', 'reject', 'skeptical', 'sceptical', 'worry', 'concern', 'costly', 'cost'}
UNSURE_WORDS = {'unsure', 'not sure', 'mixed', 'depends', 'neutral', 'no opinion', 'no strong opinion'}
NO_OPINION_WORDS = {'no opinion', 'no strong opinion', 'neutral', 'neither way'}
RED_LINE_WORDS = {'red line', 'non-negotiable', 'dealbreaker', 'deal breaker', 'must not', "can't support", 'cannot support'}
BIOGRAPHY_HINTS = {'kids', 'children', 'family', 'work', 'job', 'school', 'rent', 'mortgage', 'caregiver', 'retired', 'student'}
STOPWORDS = {
    'about', 'ballot', 'candidate', 'candidates', 'contest', 'guide', 'issue', 'issues', 'measure',
    'packet', 'please', 'question', 'their', 'there', 'these', 'those', 'vote', 'voter', 'voting',
}


class ConversationEngine:
    def __init__(
        self,
        store: ArtifactStore,
        settings: Settings,
        *,
        report_generator: Callable[[str], dict[str, Any]],
    ) -> None:
        self.store = store
        self.settings = settings
        self.report_generator = report_generator
        self._prompt_template = self.settings.prompts_root.joinpath('agent-system-template.md').read_text(encoding='utf-8')
        self._tool_contract = json.loads(self.settings.schemas_root.joinpath('conversation-tool-contract.json').read_text(encoding='utf-8'))

    def _phase_label(self, phase: str) -> str:
        return dict(PHASES).get(phase, phase.title())

    def _phase_index(self, phase: str) -> int:
        for idx, (name, _label) in enumerate(PHASES, start=1):
            if name == phase:
                return idx
        return 1

    def _load_session(self, workspace_id: str) -> dict[str, Any] | None:
        session = self.store.latest(workspace_id, 'session')
        return dict(session.metadata) if session else None

    def _session_body(self, session: dict[str, Any]) -> str:
        answers = session.get('explicit_answers', {})
        factors = session.get('factor_memory', [])
        lines = [
            '# Conversation session',
            '',
            f"- Phase: {session.get('current_phase')}",
            f"- Current node: {session.get('current_node_id')}",
            f"- Answered: {session.get('answered_count', 0)} / {session.get('total_count', 0)}",
            f"- Report gate open: {bool(session.get('awaiting_report_confirmation'))}",
            '',
            '## Biography memory',
            '',
            session.get('biography_memory') or 'Not captured yet.',
            '',
            '## Explicit answers',
            '',
        ]
        if answers:
            for answer in answers.values():
                lines.append(
                    f"- {answer['label']}: direction={answer.get('direction')}, weight={answer.get('weight')}, red_line={bool(answer.get('red_line'))}"
                )
        else:
            lines.append('- None yet.')
        lines.extend(['', '## Factor memory', ''])
        if factors:
            for factor in factors:
                lines.append(f"- {factor['label']}: {factor['text']}")
        else:
            lines.append('- None yet.')
        return '\n'.join(lines) + '\n'

    def _save_session(self, workspace_id: str, session: dict[str, Any]) -> dict[str, Any]:
        nodes = self.list_nodes(workspace_id)
        progress = self.progress_payload(workspace_id, session=session, nodes=nodes)
        session.update(
            {
                'answered_count': progress['answered_count'],
                'total_count': progress['total_count'],
                'remaining_count': progress['remaining_count'],
                'current_phase': progress['current_phase'],
                'current_phase_label': progress['current_phase_label'],
                'phase_index': progress['phase_index'],
                'phase_count': progress['phase_count'],
            }
        )
        self.store.write_artifact(
            workspace_id,
            'session',
            'active-session',
            {
                'id': 'session:active',
                **session,
            },
            body=self._session_body(session),
        )
        return session

    def _turn_slug(self, role: str) -> str:
        return f"{role}-{self.store.now().replace(':', '').replace('-', '').replace('.', '').lower()}"

    def _store_turn(
        self,
        workspace_id: str,
        *,
        role: str,
        text: str,
        intent: str,
        session: dict[str, Any],
        node: dict[str, Any] | None,
        extra: dict[str, Any] | None = None,
    ) -> ArtifactRecord:
        slug = self._turn_slug(role)
        metadata = {
            'id': 'turn:' + slug,
            'role': role,
            'intent': intent,
            'phase': session.get('current_phase'),
            'node_id': node.get('node_id') if node else None,
            'node_label': node.get('label') if node else None,
            'parents': ['session:active'] + ([node['node_id']] if node else []),
            'source_refs': node.get('source_refs', []) if node else [],
        }
        if extra:
            metadata.update(extra)
        return self.store.write_artifact(workspace_id, 'turn', slug, metadata, body=text)

    def list_turns(self, workspace_id: str) -> list[dict[str, Any]]:
        turns = [
            {
                'id': item.id,
                'role': item.metadata.get('role', 'assistant'),
                'text': item.body,
                'intent': item.metadata.get('intent', ''),
                'phase': item.metadata.get('phase', ''),
                'node_id': item.metadata.get('node_id'),
                'node_label': item.metadata.get('node_label'),
                'created_at': item.metadata.get('created_at'),
                'audio_url': item.metadata.get('audio_url'),
            }
            for item in self.store.list_artifacts(workspace_id, 'turn')
        ]
        return sorted(turns, key=lambda turn: (turn.get('created_at') or '', turn.get('id') or ''))

    def list_nodes(self, workspace_id: str) -> list[dict[str, Any]]:
        nodes = []
        for item in self.store.list_artifacts(workspace_id, 'question'):
            if item.metadata.get('node_id'):
                node = dict(item.metadata)
                node['artifact_id'] = item.id
                nodes.append(node)
        return sorted(nodes, key=lambda node: int(node.get('index', 0)))

    def _issue_nodes(self, workspace_id: str) -> list[dict[str, Any]]:
        issues = self.store.list_artifacts(workspace_id, 'issue')
        if issues:
            return [
                {
                    'phase': 'packet',
                    'kind': 'issue',
                    'label': issue.metadata.get('issue_label', issue.id),
                    'prompt': (
                        f"When positions touch {issue.metadata.get('issue_label', issue.id).lower()}, "
                        'do you lean supportive, skeptical, opposed, mixed, or no strong opinion — and how much does it matter to you?'
                    ),
                    'why_this_matters': (
                        f"This is one of the packet-derived issues from your uploaded guide, and I need your explicit direction on "
                        f"{issue.metadata.get('issue_label', issue.id).lower()} so I do not guess for you."
                    ),
                    'source_refs': issue.metadata.get('source_refs', []),
                }
                for issue in issues
            ]
        contests = self.store.list_artifacts(workspace_id, 'contest')
        fallback_label = contests[0].metadata.get('contest_name', 'this ballot') if contests else 'this ballot'
        return [
            {
                'phase': 'packet',
                'kind': 'issue',
                'label': fallback_label,
                'prompt': f"What is your overall lean on {fallback_label} and how much should it matter in the report?",
                'why_this_matters': 'I need at least one packet-grounded priority node before I can write a trustworthy report.',
                'source_refs': contests[0].metadata.get('source_refs', []) if contests else ['packet:primary'],
            }
        ]

    def build_backbone(self, workspace_id: str) -> list[dict[str, Any]]:
        existing = self.list_nodes(workspace_id)
        if existing:
            return existing

        issue_nodes = self._issue_nodes(workspace_id)
        raw_nodes: list[dict[str, Any]] = [
            {
                'phase': 'rapport',
                'kind': 'rapport',
                'label': 'Biography and daily context',
                'prompt': 'Tell me a little about yourself and the people or routines this vote affects.',
                'why_this_matters': 'This helps me ground the rest of the conversation in your real life instead of treating you like a generic voter.',
                'source_refs': ['packet:primary'],
            },
            {
                'phase': 'rapport',
                'kind': 'rapport',
                'label': 'What matters most right now',
                'prompt': 'What matters most right now that you want me to keep in mind while we go through this ballot?',
                'why_this_matters': 'I want the packet questions to stay tied to the priorities you actually care about.',
                'source_refs': ['packet:primary'],
            },
            *issue_nodes,
            {
                'phase': 'review',
                'kind': 'review',
                'label': 'Anything else to factor in',
                'prompt': 'Before I write the report, is there anything else you want me to factor in — even if the packet may not say much about it?',
                'why_this_matters': 'This is where you can add exceptions, tradeoffs, or lived experience that the packet may not spell out.',
                'source_refs': ['packet:primary'],
            },
            {
                'phase': 'report',
                'kind': 'report_gate',
                'label': 'Report confirmation',
                'prompt': 'I have enough to write the report. If you are ready, say “yes, make it.”',
                'why_this_matters': 'The report should only be generated after you explicitly confirm that I should write it.',
                'source_refs': ['packet:primary'],
            },
        ]

        for index, node in enumerate(raw_nodes, start=1):
            phase = node['phase']
            node_id = 'node:' + self.store.slugify(f"{phase}-{index}-{node['label']}", 72)
            completion_rule = {
                'requires_direction': phase == 'packet',
                'requires_weight': phase == 'packet',
                'requires_red_line_status': phase == 'packet',
                'requires_reason_text': phase == 'packet',
            }
            clarification_rule = {
                'ask_when_direction_missing': phase == 'packet',
                'ask_when_answer_is_mixed': phase == 'packet',
            }
            self.store.write_artifact(
                workspace_id,
                'question',
                node_id.replace(':', '-'),
                {
                    'id': 'question:' + self.store.slugify(node_id, 72),
                    'node_id': node_id,
                    'phase': phase,
                    'kind': node['kind'],
                    'label': node['label'],
                    'prompt': node['prompt'],
                    'why_this_matters': node['why_this_matters'],
                    'completion_rule': completion_rule,
                    'clarification_rule': clarification_rule,
                    'source_refs': node['source_refs'],
                    'index': index,
                    'phase_label': self._phase_label(phase),
                    'phase_index': self._phase_index(phase),
                },
                body=f"# {node['label']}\n\n{node['prompt']}\n",
            )
        return self.list_nodes(workspace_id)

    def _report_ready(self, session: dict[str, Any], nodes: list[dict[str, Any]]) -> bool:
        non_report_nodes = [node['node_id'] for node in nodes if node['phase'] != 'report']
        completed = set(session.get('completed_node_ids', []))
        return all(node_id in completed for node_id in non_report_nodes)

    def _current_node(self, session: dict[str, Any], nodes: list[dict[str, Any]]) -> dict[str, Any]:
        completed = set(session.get('completed_node_ids', []))
        for node in nodes:
            if node['node_id'] not in completed:
                return node
        return nodes[-1]

    def _missing_fields(self, session: dict[str, Any], node: dict[str, Any]) -> list[str]:
        if node['phase'] == 'rapport':
            return [] if node['node_id'] in session.get('completed_node_ids', []) else ['response']
        if node['phase'] == 'review':
            return [] if node['node_id'] in session.get('completed_node_ids', []) else ['review_response']
        if node['phase'] == 'report':
            return [] if session.get('completed') else ['explicit_confirmation']
        answer = session.get('explicit_answers', {}).get(node['node_id'], {})
        missing = []
        if not answer.get('direction'):
            missing.append('direction')
        if answer.get('weight') is None:
            missing.append('weight')
        if answer.get('red_line') is None:
            missing.append('red_line')
        if not answer.get('reason_text'):
            missing.append('reason_text')
        return missing

    def progress_payload(
        self,
        workspace_id: str,
        *,
        session: dict[str, Any] | None = None,
        nodes: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        session = session or self._load_session(workspace_id) or {}
        nodes = nodes or self.list_nodes(workspace_id)
        current = self._current_node(session, nodes)
        answered_count = len(session.get('completed_node_ids', []))
        total_count = len(nodes)
        remaining_count = max(total_count - answered_count, 0)
        current_index = next((idx for idx, node in enumerate(nodes, start=1) if node['node_id'] == current['node_id']), 1)
        return {
            'answered_count': answered_count,
            'total_count': total_count,
            'remaining_count': remaining_count,
            'current_index': current_index,
            'current_label': current.get('label', ''),
            'current_phase': current.get('phase', 'rapport'),
            'current_phase_label': self._phase_label(current.get('phase', 'rapport')),
            'phase_index': self._phase_index(current.get('phase', 'rapport')),
            'phase_count': len(PHASES),
            'awaiting_report_confirmation': bool(session.get('awaiting_report_confirmation')),
            'completed': bool(session.get('completed')),
            'report_ready': self._report_ready(session, nodes),
        }

    def _tool_summary(self) -> str:
        return '\n'.join(f"- {tool['name']}: {tool['purpose']}" for tool in self._tool_contract['tools'])

    def _explicit_answer_summary(self, session: dict[str, Any]) -> str:
        answers = session.get('explicit_answers', {})
        if not answers:
            return 'No explicit packet-priority answers captured yet.'
        return '\n'.join(
            f"- {answer['label']}: {answer.get('direction')}, weight {answer.get('weight')}, red line {bool(answer.get('red_line'))}"
            for answer in answers.values()
        )

    def _recent_turns_text(self, workspace_id: str, limit: int = 6) -> str:
        turns = self.list_turns(workspace_id)[-limit:]
        return '\n'.join(f"{turn['role']}: {turn['text']}" for turn in turns)

    def build_live_prompt(self, workspace_id: str, session: dict[str, Any], node: dict[str, Any], *, packet_context: str = '') -> str:
        progress = self.progress_payload(workspace_id, session=session)
        replacements = {
            '{{current_objective}}': self._current_objective(node),
            '{{phase_label}}': progress['current_phase_label'],
            '{{phase_index}}': str(progress['phase_index']),
            '{{phase_count}}': str(progress['phase_count']),
            '{{answered_count}}': str(progress['answered_count']),
            '{{total_count}}': str(progress['total_count']),
            '{{remaining_count}}': str(progress['remaining_count']),
            '{{report_ready}}': 'true' if progress['report_ready'] else 'false',
            '{{node_label}}': node.get('label', ''),
            '{{node_prompt}}': node.get('prompt', ''),
            '{{node_why}}': node.get('why_this_matters', ''),
            '{{node_completion_rule}}': json.dumps(node.get('completion_rule', {}), sort_keys=True),
            '{{node_missing_fields}}': ', '.join(self._missing_fields(session, node)) or 'none',
            '{{biography_memory}}': session.get('biography_memory') or 'No biography memory captured yet.',
            '{{explicit_answer_summary}}': self._explicit_answer_summary(session),
            '{{packet_context}}': packet_context or 'No packet excerpts needed for this turn.',
            '{{tool_summary}}': self._tool_summary(),
        }
        prompt = self._prompt_template
        for token, value in replacements.items():
            prompt = prompt.replace(token, value)
        recent_turns = self._recent_turns_text(workspace_id)
        return prompt + '\n\n## Recent conversation turns\n\n' + (recent_turns or 'No conversation turns yet.')

    def _current_objective(self, node: dict[str, Any]) -> str:
        if node['phase'] == 'rapport':
            return 'Current objective: establish biography memory.'
        if node['phase'] == 'packet':
            return f"Current objective: capture the user's stance on {node['label'].lower()}."
        if node['phase'] == 'review':
            return 'Current objective: collect final user factors and exceptions before report writing.'
        return 'Current objective: confirm readiness before generating the report.'

    def _maybe_model_rewrite(self, prompt: str, user_text: str, fallback_text: str) -> str:
        if self.settings.runtime_mode != 'llama_cpp':
            return fallback_text
        if not self.settings.llm_base_url or not self.settings.llm_model:
            return fallback_text
        payload = {
            'model': self.settings.llm_model,
            'messages': [
                {'role': 'system', 'content': prompt},
                {
                    'role': 'user',
                    'content': (
                        'Draft the next assistant turn. Preserve the factual claims, progress facts, and report gate behavior in this reply seed.\n\n'
                        f"Latest user turn:\n{user_text}\n\nReply seed:\n{fallback_text}"
                    ),
                },
            ],
            'temperature': 0.2,
        }
        try:
            req = urlrequest.Request(
                self.settings.llm_base_url.rstrip('/') + '/v1/chat/completions',
                data=json.dumps(payload).encode('utf-8'),
                headers={'Content-Type': 'application/json'},
            )
            with urlrequest.urlopen(req, timeout=120) as response:
                raw = json.loads(response.read().decode('utf-8'))
            content = raw['choices'][0]['message']['content'].strip()
            return content or fallback_text
        except (KeyError, IndexError, TimeoutError, urlerror.URLError, json.JSONDecodeError):
            return fallback_text

    def _tokenize(self, text: str) -> list[str]:
        return [
            token.lower()
            for token in re.findall(r'[A-Za-z][A-Za-z-]{2,}', text)
            if token.lower() not in STOPWORDS
        ]

    def lookup_packet_topic(self, workspace_id: str, topic_text: str) -> dict[str, Any]:
        tokens = self._tokenize(topic_text)
        if not tokens:
            return {'matches': [], 'packet_silent': True}
        scored: list[tuple[int, str, str, list[str]]] = []
        for artifact_type in ('issue', 'contest', 'segment'):
            for item in self.store.list_artifacts(workspace_id, artifact_type):
                haystacks = [
                    item.body.lower(),
                    str(item.metadata.get('summary', '')).lower(),
                    str(item.metadata.get('issue_label', '')).lower(),
                    str(item.metadata.get('contest_name', '')).lower(),
                ]
                score = sum(1 for token in tokens if any(token in haystack for haystack in haystacks))
                if score:
                    label = item.metadata.get('issue_label') or item.metadata.get('contest_name') or item.id
                    excerpt = item.metadata.get('summary') or re.sub(r'\s+', ' ', item.body)[:260]
                    refs = item.metadata.get('source_refs', []) or [item.id]
                    scored.append((score, str(label), str(excerpt), list(refs)))
        scored.sort(key=lambda row: (-row[0], row[1]))
        matches = [
            {'label': label, 'excerpt': excerpt, 'source_refs': refs}
            for _score, label, excerpt, refs in scored[:3]
        ]
        return {'matches': matches, 'packet_silent': not matches}

    def _classify_intent(self, text: str, session: dict[str, Any], node: dict[str, Any]) -> str:
        normalized = re.sub(r'\s+', ' ', text.strip().lower())
        if not normalized:
            return 'clarification_reply'
        if (node['phase'] == 'report' or session.get('awaiting_report_confirmation')) and normalized in REPORT_CONFIRM_WORDS:
            return 'report_confirm'
        if (node['phase'] == 'report' or session.get('awaiting_report_confirmation')) and normalized in REPORT_DEFER_WORDS:
            return 'report_defer'
        if 'how many' in normalized or 'how much longer' in normalized or 'how many left' in normalized or 'questions left' in normalized:
            return 'meta_progress'
        if normalized.startswith('why') or 'why are you asking' in normalized or 'why this' in normalized:
            return 'meta_why'
        if 'repeat' in normalized or 'say that again' in normalized or 'what was the question again' in normalized:
            return 'meta_repeat'
        if 'change something' in normalized or normalized.startswith('change ') or normalized.startswith('i want to change'):
            return 'revision_request'
        if normalized.endswith('?') and (
            any(token in normalized for token in ('packet', 'measure', 'proposition', 'candidate', 'contest', 'ballot'))
            or self._tokenize(normalized)
        ):
            return 'packet_question'
        if node['phase'] == 'review':
            return 'user_factor'
        if node['phase'] == 'rapport':
            if any(word in normalized for word in ('weather', 'joke', 'sports')):
                return 'off_topic'
            return 'direct_answer'
        if node['phase'] == 'packet':
            parsed = self._parse_issue_answer(text)
            if parsed['direction']:
                return 'direct_answer'
            if parsed['reason_text']:
                return 'partial_answer'
            return 'off_topic'
        if node['phase'] == 'report':
            return 'clarification_reply'
        return 'direct_answer'

    def _parse_issue_answer(self, text: str) -> dict[str, Any]:
        normalized = re.sub(r'\s+', ' ', text.strip().lower())
        support = any(word in normalized for word in SUPPORT_WORDS)
        oppose = any(word in normalized for word in OPPOSE_WORDS)
        unsure = any(word in normalized for word in UNSURE_WORDS)
        no_opinion = any(word in normalized for word in NO_OPINION_WORDS)
        direction = None
        if support and oppose:
            direction = 'mixed'
        elif support:
            direction = 'support'
        elif oppose:
            direction = 'oppose'
        elif no_opinion:
            direction = 'no_opinion'
        elif unsure:
            direction = 'unsure'
        digits = re.search(r'\b(10|[0-9])\b', normalized)
        weight = int(digits.group(1)) if digits else None
        if weight is None:
            if any(token in normalized for token in ('most important', 'extremely important', 'top priority')):
                weight = 10
            elif any(token in normalized for token in ('very important', 'high priority')):
                weight = 8
            elif any(token in normalized for token in ('important', 'matters a lot')):
                weight = 6
            elif any(token in normalized for token in ('a little', 'minor', 'small issue', 'low priority')):
                weight = 2
        red_line = True if any(token in normalized for token in RED_LINE_WORDS) else None
        if red_line is None and direction:
            red_line = False
        return {
            'direction': direction,
            'weight': weight if weight is not None else (5 if direction else None),
            'red_line': red_line,
            'reason_text': text.strip(),
        }

    def _update_biography_memory(self, workspace_id: str, session: dict[str, Any], fragments: list[str]) -> None:
        text = ' '.join(fragment.strip() for fragment in fragments if fragment.strip())
        if not text:
            return
        text = re.sub(r'\s+', ' ', text).strip()
        session['biography_memory'] = text
        self.store.write_artifact(
            workspace_id,
            'memory',
            'biography-memory',
            {
                'id': 'memory:biography',
                'memory_kind': 'biography',
                'summary': text,
                'parents': ['session:active'],
                'source_refs': ['packet:primary'],
            },
            body=f"# Biography memory\n\n{text}\n",
        )

    def _update_profile_artifact(self, workspace_id: str, session: dict[str, Any]) -> None:
        answers = [
            {
                'node_id': answer['node_id'],
                'label': answer['label'],
                'preference': answer.get('direction', 'no_opinion'),
                'weight': answer.get('weight', 0),
                'red_line': bool(answer.get('red_line')),
                'reason_text': answer.get('reason_text', ''),
                'source_turn_id': answer.get('source_turn_id'),
                'source_refs': answer.get('source_refs', []),
            }
            for answer in session.get('explicit_answers', {}).values()
        ]
        parents = [node_id for node_id in session.get('completed_node_ids', []) if node_id.startswith('node:')]
        self.store.write_artifact(
            workspace_id,
            'profile',
            'active-profile',
            {
                'id': 'profile:active',
                'origin_class': 'user-entered',
                'biography_memory': session.get('biography_memory', ''),
                'answers': answers,
                'selected_contest_ids': [contest.id for contest in self.store.list_artifacts(workspace_id, 'contest')],
                'parents': parents,
            },
            body='# Conversation profile\n\n' + '\n'.join(
                f"- **{answer['label']}** — direction: {answer['preference']}, weight: {answer['weight']}, red line: {answer['red_line']}"
                for answer in answers
            ) + '\n',
        )

    def _save_factor_memory(self, workspace_id: str, session: dict[str, Any], text: str, turn: ArtifactRecord) -> None:
        lookup = self.lookup_packet_topic(workspace_id, text)
        factor = {
            'label': 'Additional factor',
            'text': text.strip(),
            'source_refs': lookup['matches'][0]['source_refs'] if lookup['matches'] else [],
            'evidence_state': 'packet-supported' if lookup['matches'] else 'no-packet-evidence',
        }
        session.setdefault('factor_memory', []).append(factor)
        slug = self.store.slugify(text, 48)
        note = self.store.write_artifact(
            workspace_id,
            'note',
            slug,
            {
                'id': 'note:' + slug,
                'origin_class': 'user-entered',
                'label': factor['label'],
                'text': factor['text'],
                'source_class': 'user-entered',
                'evidence_state': factor['evidence_state'],
                'source_refs': factor['source_refs'],
                'parents': [turn.id],
            },
            body=f"# Additional factor\n\n{text.strip()}\n",
        )
        self.store.write_artifact(
            workspace_id,
            'memory',
            'factor-' + slug,
            {
                'id': 'memory:factor-' + slug,
                'memory_kind': 'factor',
                'summary': factor['text'],
                'parents': [note.id, turn.id],
                'source_refs': factor['source_refs'],
            },
            body=f"# Factor memory\n\n{text.strip()}\n",
        )

    def _mark_complete(self, session: dict[str, Any], node: dict[str, Any]) -> None:
        completed = set(session.get('completed_node_ids', []))
        completed.add(node['node_id'])
        session['completed_node_ids'] = sorted(completed)
        session['clarification_needed'] = False
        session['clarification_missing_fields'] = []

    def _next_prompt_prefix(self, previous_node: dict[str, Any], next_node: dict[str, Any], session: dict[str, Any], nodes: list[dict[str, Any]]) -> str:
        packet_completed = len([node_id for node_id in session.get('completed_node_ids', []) if node_id in {node['node_id'] for node in nodes if node['phase'] == 'packet'}])
        total_count = len(nodes)
        answered_count = len(session.get('completed_node_ids', []))
        if previous_node['phase'] != next_node['phase']:
            if next_node['phase'] == 'packet':
                return f"Nice — I know enough about you to move into the packet-specific questions. We're {answered_count} of {total_count} in.\n\n"
            if next_node['phase'] == 'review':
                return 'We have the packet priorities covered. One more review question before the report gate.\n\n'
            if next_node['phase'] == 'report':
                return 'I have enough structure to open the report gate.\n\n'
        if next_node['phase'] == 'packet' and packet_completed and packet_completed % 3 == 0:
            return f"Nice — we're {answered_count} of {total_count} in.\n\n"
        return ''

    def start(self, workspace_id: str) -> dict[str, Any]:
        nodes = self.build_backbone(workspace_id)
        session = self._load_session(workspace_id)
        if session:
            return self.state(workspace_id, session=session, nodes=nodes)
        first_node = nodes[0]
        session = {
            'current_phase': first_node['phase'],
            'current_node_id': first_node['node_id'],
            'biography_memory': '',
            'explicit_answers': {},
            'clarification_needed': False,
            'clarification_missing_fields': [],
            'awaiting_report_confirmation': False,
            'completed': False,
            'recent_off_topic_count': 0,
            'completed_node_ids': [],
            'factor_memory': [],
            'rapport_fragments': [],
        }
        session = self._save_session(workspace_id, session)
        assistant_turn = self._store_turn(
            workspace_id,
            role='assistant',
            text=first_node['prompt'],
            intent='prompt',
            session=session,
            node=first_node,
        )
        session['last_assistant_turn_id'] = assistant_turn.id
        self._save_session(workspace_id, session)
        return self.state(workspace_id, session=session, nodes=nodes)

    def state(self, workspace_id: str, *, session: dict[str, Any] | None = None, nodes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        session = session or self._load_session(workspace_id)
        if not session:
            return self.start(workspace_id)
        nodes = nodes or self.list_nodes(workspace_id)
        current_node = self._current_node(session, nodes)
        progress = self.progress_payload(workspace_id, session=session, nodes=nodes)
        return {
            'session': session,
            'progress': progress,
            'current_node': {
                **current_node,
                'missing_fields': self._missing_fields(session, current_node),
            },
            'transcript': self.list_turns(workspace_id),
            'voice_playback_default': self.settings.voice_playback_default,
        }

    def submit_turn(self, workspace_id: str, text: str) -> dict[str, Any]:
        nodes = self.build_backbone(workspace_id)
        session = self._load_session(workspace_id)
        if not session:
            session = self.start(workspace_id)['session']
        current_node = self._current_node(session, nodes)
        intent = self._classify_intent(text, session, current_node)
        user_turn = self._store_turn(
            workspace_id,
            role='user',
            text=text,
            intent=intent,
            session=session,
            node=current_node,
        )
        session['last_user_turn_id'] = user_turn.id
        fallback_reply = self._handle_intent(workspace_id, session, nodes, current_node, text, intent, user_turn)
        current_after = self._current_node(session, nodes)
        packet_context = ''
        if intent == 'packet_question':
            lookup = self.lookup_packet_topic(workspace_id, text)
            if lookup['matches']:
                packet_context = '\n'.join(
                    f"- {match['label']}: {match['excerpt']} ({', '.join(match['source_refs'])})"
                    for match in lookup['matches']
                )
            else:
                packet_context = 'Packet lookup result: the uploaded guide appears silent on this topic.'
        live_prompt = self.build_live_prompt(workspace_id, session, current_after, packet_context=packet_context)
        assistant_text = self._maybe_model_rewrite(live_prompt, text, fallback_reply)
        assistant_turn = self._store_turn(
            workspace_id,
            role='assistant',
            text=assistant_text,
            intent='assistant_reply',
            session=session,
            node=current_after,
            extra={'prompt_preview': live_prompt[:4000]},
        )
        session['last_assistant_turn_id'] = assistant_turn.id
        self._save_session(workspace_id, session)
        return self.state(workspace_id, session=session, nodes=nodes)

    def _handle_intent(
        self,
        workspace_id: str,
        session: dict[str, Any],
        nodes: list[dict[str, Any]],
        current_node: dict[str, Any],
        text: str,
        intent: str,
        user_turn: ArtifactRecord,
    ) -> str:
        if intent == 'meta_progress':
            progress = self.progress_payload(workspace_id, session=session, nodes=nodes)
            return (
                f"You're in phase {progress['phase_index']} of {progress['phase_count']} — {progress['current_phase_label'].lower()}. "
                f"I have {progress['answered_count']} answered and {progress['remaining_count']} left. "
                + ('The report gate is open.' if progress['report_ready'] else f"Current question: {current_node['label']}.")
            )
        if intent == 'meta_why':
            return f"I'm asking because {current_node['why_this_matters']} Current question: {current_node['prompt']}"
        if intent == 'meta_repeat':
            return current_node['prompt']
        if intent == 'packet_question':
            lookup = self.lookup_packet_topic(workspace_id, text)
            if lookup['matches']:
                bullets = '\n'.join(
                    f"- {match['label']}: {match['excerpt']} ({', '.join(match['source_refs'])})"
                    for match in lookup['matches']
                )
                return (
                    "Here is what I can say from the packet...\n"
                    f"{bullets}\n"
                    "I do not want to invent packet details that are not actually there.\n"
                    f"Coming back to the current question... {current_node['prompt']}"
                )
            return (
                "Here is what I can say from the packet... I did not find direct packet evidence about that in the uploaded guide.\n"
                "I do not want to invent packet details that are not actually there.\n"
                f"Coming back to the current question... {current_node['prompt']}"
            )
        if intent == 'off_topic':
            count = int(session.get('recent_off_topic_count', 0)) + 1
            session['recent_off_topic_count'] = count
            if any(token in text.lower() for token in BIOGRAPHY_HINTS):
                fragments = list(session.get('rapport_fragments', []))
                fragments.append(text.strip())
                session['rapport_fragments'] = fragments
                self._update_biography_memory(workspace_id, session, fragments)
            if count == 1:
                return f"That makes sense. I'm noting it because it may affect how I explain things later. Coming back to the current question... {current_node['prompt']}"
            return f"I can pause if you want, but if you're ready to keep going, let's come back to this: {current_node['prompt']}"
        session['recent_off_topic_count'] = 0
        if intent in {'report_defer', 'revision_request'}:
            session['awaiting_report_confirmation'] = False
            for node in nodes:
                if node['phase'] == 'review':
                    session['current_node_id'] = node['node_id']
                    completed = set(session.get('completed_node_ids', []))
                    completed.discard(node['node_id'])
                    session['completed_node_ids'] = sorted(completed)
                    break
            return 'No problem. Tell me what you want me to revise or add before I write the report.'
        if intent == 'report_confirm':
            if not self._report_ready(session, nodes):
                return f"Not quite yet. I still need to finish {current_node['label'].lower()} before I can write the report."
            self._mark_complete(session, current_node)
            result = self.report_generator(workspace_id)
            session['awaiting_report_confirmation'] = False
            session['completed'] = True
            return (
                "Yes — I'm writing it now. Your PDF and DOCX report are ready in the exports section. "
                f"I also recorded the output at {Path(result['pdf_path']).name} and {Path(result['docx_path']).name}."
            )
        if current_node['phase'] == 'rapport':
            fragments = list(session.get('rapport_fragments', []))
            fragments.append(text.strip())
            session['rapport_fragments'] = fragments
            if current_node['index'] == 2:
                self._update_biography_memory(workspace_id, session, fragments)
            self._mark_complete(session, current_node)
            next_node = self._current_node(session, nodes)
            session['current_node_id'] = next_node['node_id']
            prefix = self._next_prompt_prefix(current_node, next_node, session, nodes)
            if next_node['phase'] == 'report':
                session['awaiting_report_confirmation'] = True
            return prefix + next_node['prompt']
        if current_node['phase'] == 'review':
            if text.strip() and text.strip().lower() not in {'no', 'nope', 'nothing', 'nothing else'}:
                self._save_factor_memory(workspace_id, session, text, user_turn)
            self._mark_complete(session, current_node)
            self._update_profile_artifact(workspace_id, session)
            next_node = self._current_node(session, nodes)
            session['current_node_id'] = next_node['node_id']
            session['awaiting_report_confirmation'] = True
            prefix = self._next_prompt_prefix(current_node, next_node, session, nodes)
            return prefix + next_node['prompt']
        if current_node['phase'] == 'report':
            session['awaiting_report_confirmation'] = True
            return 'I only generate the report after an explicit yes. If you are ready, say “yes, make it.”'

        parsed = self._parse_issue_answer(text)
        if not parsed['direction']:
            session['clarification_needed'] = True
            session['clarification_missing_fields'] = ['direction']
            return (
                "I can tell this matters to you, but I still need your direction. "
                "Do you lean supportive, skeptical, opposed, mixed, or no strong opinion on it?"
            )
        answer = {
            'node_id': current_node['node_id'],
            'label': current_node['label'],
            'direction': parsed['direction'],
            'weight': parsed['weight'],
            'red_line': parsed['red_line'],
            'reason_text': parsed['reason_text'],
            'source_turn_id': user_turn.id,
            'source_refs': current_node.get('source_refs', []),
        }
        session.setdefault('explicit_answers', {})[current_node['node_id']] = answer
        self._update_profile_artifact(workspace_id, session)
        self._mark_complete(session, current_node)
        next_node = self._current_node(session, nodes)
        session['current_node_id'] = next_node['node_id']
        if next_node['phase'] == 'report':
            session['awaiting_report_confirmation'] = True
        prefix = self._next_prompt_prefix(current_node, next_node, session, nodes)
        return prefix + next_node['prompt']
