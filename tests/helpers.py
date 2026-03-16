from __future__ import annotations

from pathlib import Path
import sys

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = ROOT / 'apps' / 'ourbox-compass'
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from app.config import Settings


def build_settings(tmp_path: Path, *, tts_provider: str = 'mock') -> Settings:
    data_root = tmp_path / 'data'
    guides_root = tmp_path / 'guides'
    data_root.mkdir(parents=True, exist_ok=True)
    guides_root.mkdir(parents=True, exist_ok=True)
    return Settings(
        data_root=data_root,
        guides_root=guides_root,
        prompts_root=(ROOT / 'prompts').resolve(),
        schemas_root=(ROOT / 'schemas').resolve(),
        runtime_mode='heuristic',
        llm_base_url=None,
        llm_model=None,
        tts_provider=tts_provider,
        espeak_bin='espeak-ng',
        voice_playback_default=True,
    )


def write_sample_packet_pdf(path: Path) -> Path:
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
    return path
