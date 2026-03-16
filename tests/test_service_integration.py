from __future__ import annotations

from pathlib import Path

from tests.helpers import build_settings, write_sample_packet_pdf

from app.analysis import CompassService
from app.artifact_store import ArtifactStore


def _last_assistant_text(state: dict) -> str:
    for turn in reversed(state['transcript']):
        if turn['role'] == 'assistant':
            return turn['text']
    raise AssertionError('assistant turn missing')


def test_conversation_flow_meta_questions_and_report_gate(tmp_path):
    pdf = write_sample_packet_pdf(tmp_path / 'external-guides' / 'sample-guide.pdf')
    settings = build_settings(tmp_path)
    store = ArtifactStore(settings.data_root)
    service = CompassService(store, settings)

    snapshot = service.create_from_pdf(pdf, 'External guide smoke')
    workspace_id = snapshot['workspace']['workspace_id']

    assert store.get_active_workspace() == workspace_id
    assert service.bootstrap()['active_workspace_id'] == workspace_id
    assert snapshot['workspace']['last_activity_at'] >= snapshot['workspace']['created_at']
    assert snapshot['packet']['page_count'] >= 1
    assert len(snapshot['issues']) >= 1
    assert snapshot['conversation']['current_node']['phase'] == 'rapport'
    assert snapshot['conversation']['current_node']['prompt'] == 'Tell me a little about yourself and the people or routines this vote affects.'

    state = service.submit_turn(workspace_id, 'I live with three kids and use local schools, buses, and parks every week.')
    assert 'What matters most right now' in _last_assistant_text(state)

    state = service.submit_turn(workspace_id, 'Safety, school funding, and cost of living matter most to me.')
    assert state['current_node']['phase'] == 'packet'

    state = service.submit_turn(workspace_id, 'How many questions are left?')
    progress_text = _last_assistant_text(state).lower()
    assert 'phase 2 of 4' in progress_text
    assert 'left' in progress_text

    state = service.submit_turn(workspace_id, 'Why are you asking me this?')
    assert "I'm asking because" in _last_assistant_text(state)

    issue_label = service.conversation_state(workspace_id)['current_node']['label']
    state = service.submit_turn(workspace_id, f'What does the packet say about {issue_label}?')
    packet_text = _last_assistant_text(state)
    assert 'Here is what I can say from the packet...' in packet_text
    assert 'I do not want to invent packet details that are not actually there.' in packet_text
    assert 'Coming back to the current question...' in packet_text

    while True:
        state = service.conversation_state(workspace_id)
        if state['current_node']['phase'] != 'packet':
            break
        state = service.submit_turn(
            workspace_id,
            'I support it. It is very important to me, about an 8, and it is not a red line.',
        )

    assert state['current_node']['phase'] == 'review'
    state = service.submit_turn(
        workspace_id,
        'Please also factor in disability access and bus reliability, even if the packet is thin on both.',
    )
    assert state['current_node']['phase'] == 'report'
    assert state['progress']['awaiting_report_confirmation'] is True

    state = service.submit_turn(workspace_id, 'not yet')
    assert state['current_node']['phase'] == 'review'
    assert state['progress']['awaiting_report_confirmation'] is False

    state = service.submit_turn(workspace_id, 'I also want climate resilience counted.')
    assert state['current_node']['phase'] == 'report'
    assert state['progress']['report_ready'] is True

    state = service.submit_turn(workspace_id, 'yes, make it')
    assert state['session']['completed'] is True
    exports = {item['name'] for item in service.snapshot(workspace_id)['exports']}
    assert 'compass-report.pdf' in exports
    assert 'compass-report.docx' in exports
    assert service.snapshot(workspace_id)['notes']


def test_active_workspace_can_be_cleared_and_restored(tmp_path):
    pdf = write_sample_packet_pdf(tmp_path / 'external-guides' / 'active-workspace-guide.pdf')
    settings = build_settings(tmp_path)
    store = ArtifactStore(settings.data_root)
    service = CompassService(store, settings)

    snapshot = service.create_from_pdf(pdf, 'Active workspace smoke')
    workspace_id = snapshot['workspace']['workspace_id']

    assert service.active_workspace_id() == workspace_id
    service.clear_active_workspace()
    assert service.active_workspace_id() is None

    service.set_active_workspace(workspace_id)
    assert service.active_workspace_id() == workspace_id
    bootstrap = service.bootstrap()
    assert bootstrap['active_workspace_id'] == workspace_id
    assert bootstrap['active_workspace']['workspace']['workspace_id'] == workspace_id


def test_mock_tts_creates_artifacts(tmp_path):
    pdf = write_sample_packet_pdf(tmp_path / 'external-guides' / 'sample-guide.pdf')
    settings = build_settings(tmp_path, tts_provider='mock')
    store = ArtifactStore(settings.data_root)
    service = CompassService(store, settings)

    snapshot = service.create_from_pdf(pdf, 'Speech smoke')
    workspace_id = snapshot['workspace']['workspace_id']
    assistant_turn_id = next(
        turn['id']
        for turn in reversed(snapshot['conversation']['transcript'])
        if turn['role'] == 'assistant'
    )

    synthesized = service.synthesize_speech(
        workspace_id,
        'Thanks for sharing that. I will keep it in mind.',
        assistant_turn_id=assistant_turn_id,
        stem_hint='assistant-demo',
    )

    wav_path = store.media_dir(workspace_id) / Path(synthesized['filename']).name
    assert wav_path.exists()
    assert wav_path.suffix == '.wav'

    summary = service.snapshot(workspace_id)
    assert any(item['name'].endswith('.wav') for item in summary['media'])
    assert summary['artifact_summary']['artifact_counts']['speech-output'] >= 1
