from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = ROOT / 'apps' / 'ourbox-compass'
sys.path.insert(0, str(APP_ROOT))

from app.artifact_store import ArtifactStore
from app.issues import infer_issue_label


def test_artifact_store_round_trip(tmp_path):
    store = ArtifactStore(tmp_path)
    wid = store.create_workspace('Demo')
    packet = store.write_artifact(wid, 'packet', 'primary', {'id': 'packet:primary'}, body='hello')
    seg = store.write_artifact(wid, 'segment', 'page-001', {'id': 'segment:page-001', 'parents': [packet.id], 'source_refs': [packet.id]}, body='segment body')
    fit = store.write_artifact(wid, 'fit', 'demo-fit', {'id': 'fit:demo', 'parents': [seg.id], 'source_refs': [seg.id]}, body='fit body')
    assert store.latest(wid, 'fit').id == fit.id
    lineage = store.transitive_provenance(wid, fit.id)
    assert fit.id in lineage
    assert seg.id in lineage
    assert packet.id in lineage


def test_issue_inference_prefers_known_topic():
    assert infer_issue_label('Should we fund a new school?', 'school bond measure') == 'Education funding'
