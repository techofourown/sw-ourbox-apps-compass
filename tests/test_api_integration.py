from __future__ import annotations

from pathlib import Path
import importlib

from fastapi.testclient import TestClient

from tests.helpers import write_sample_packet_pdf


def _reload_main(monkeypatch, tmp_path):
    monkeypatch.setenv('COMPASS_DATA_ROOT', str((tmp_path / 'data').resolve()))
    monkeypatch.setenv('COMPASS_GUIDES_ROOT', str((tmp_path / 'guides').resolve()))
    monkeypatch.setenv('COMPASS_RUNTIME_MODE', 'heuristic')
    monkeypatch.setenv('COMPASS_TTS_PROVIDER', 'mock')

    import app.main as main

    return importlib.reload(main)


def test_upload_external_pdf_and_conversation_routes(tmp_path, monkeypatch):
    main = _reload_main(monkeypatch, tmp_path)
    client = TestClient(main.app)
    pdf = write_sample_packet_pdf(tmp_path / 'external-guides' / 'api-guide.pdf')

    with pdf.open('rb') as handle:
        response = client.post(
            '/api/compass/workspaces/upload',
            data={'workspace_name': 'API upload smoke'},
            files={'file': ('api-guide.pdf', handle, 'application/pdf')},
        )
    assert response.status_code == 200
    payload = response.json()
    workspace_id = payload['workspace']['workspace_id']
    assert payload['packet']['page_count'] >= 1
    assert payload['conversation']['current_node']['phase'] == 'rapport'

    bootstrap = client.get('/api/compass/bootstrap')
    assert bootstrap.status_code == 200
    bootstrap_payload = bootstrap.json()
    assert bootstrap_payload['active_workspace_id'] == workspace_id
    assert bootstrap_payload['active_workspace']['workspace']['workspace_id'] == workspace_id
    assert any(item['workspace_id'] == workspace_id for item in bootstrap_payload['recent_workspaces'])

    state = client.get(f'/api/compass/workspaces/{workspace_id}/conversation')
    assert state.status_code == 200
    assert state.json()['current_node']['phase'] == 'rapport'

    turn = client.post(
        f'/api/compass/workspaces/{workspace_id}/conversation/turns',
        json={'text': 'I live near schools and rely on the bus every day.'},
    )
    assert turn.status_code == 200
    turn_payload = turn.json()
    assert turn_payload['transcript'][-1]['role'] == 'assistant'

    assistant_turn_id = next(
        item['id']
        for item in reversed(turn_payload['transcript'])
        if item['role'] == 'assistant'
    )
    synthesize = client.post(
        f'/api/compass/workspaces/{workspace_id}/speech/synthesize',
        json={
            'text': 'Thanks. I will keep that in mind.',
            'assistant_turn_id': assistant_turn_id,
            'stem_hint': 'api-audio-reply',
        },
    )
    assert synthesize.status_code == 200
    synth_payload = synthesize.json()
    assert synth_payload['filename'].endswith('.wav')

    media = client.get(synth_payload['url'])
    assert media.status_code == 200
    assert media.headers['content-type'].startswith('audio/wav')

    summary = client.get(f'/api/compass/workspaces/{workspace_id}/summary')
    assert summary.status_code == 200
    summary_payload = summary.json()
    assert any(item['name'].endswith('.wav') for item in summary_payload['media'])

    cleared = client.delete('/api/compass/active-workspace')
    assert cleared.status_code == 200
    assert cleared.json()['active_workspace_id'] is None

    restored = client.post('/api/compass/active-workspace', json={'workspace_id': workspace_id})
    assert restored.status_code == 200
    assert restored.json()['active_workspace_id'] == workspace_id
