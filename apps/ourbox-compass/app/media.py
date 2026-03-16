from __future__ import annotations
from pathlib import Path
from typing import Any
import json
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont

from .artifact_store import ArtifactStore

BG = '#09101b'
CARD = '#112033'
ACCENT = '#8bd3ff'
TEXT = '#f4f7fb'
MUTED = '#b8c7d8'
SUCCESS = '#9ceebf'


def _font(size: int):
    try:
        return ImageFont.truetype('DejaVuSans.ttf', size)
    except Exception:
        return ImageFont.load_default()


def _draw_wrapped(draw: ImageDraw.ImageDraw, text: str, xy: tuple[int, int], font, fill, width: int, line_height: int):
    x, y = xy
    words = text.split()
    line = ''
    for word in words:
        trial = word if not line else line + ' ' + word
        if draw.textlength(trial, font=font) <= width:
            line = trial
        else:
            draw.text((x, y), line, font=font, fill=fill)
            y += line_height
            line = word
    if line:
        draw.text((x, y), line, font=font, fill=fill)
        y += line_height
    return y


def _frame(title: str, bullets: list[str], footer: str, out: Path) -> None:
    image = Image.new('RGB', (1080, 1920), BG)
    draw = ImageDraw.Draw(image)
    title_font = _font(64)
    body_font = _font(34)
    small_font = _font(28)
    draw.rounded_rectangle((60, 70, 1020, 1850), radius=40, fill=CARD, outline=ACCENT, width=3)
    draw.text((100, 120), 'Compass media-production mode', font=small_font, fill=ACCENT)
    draw.text((100, 175), title, font=title_font, fill=TEXT)
    y = 300
    for bullet in bullets:
        draw.ellipse((100, y + 14, 120, y + 34), fill=SUCCESS)
        y = _draw_wrapped(draw, bullet, (145, y), body_font, TEXT, 800, 46) + 14
    draw.text((100, 1740), footer, font=small_font, fill=MUTED)
    image.save(out)


def render_demo_media(store: ArtifactStore, workspace_id: str, snapshot: dict[str, Any], output_name: str = 'compass-demo.mp4') -> Path:
    media_dir = store.media_dir(workspace_id)
    packet = snapshot.get('packet') or {}
    conversation = snapshot.get('conversation') or {}
    progress = conversation.get('progress') or {}
    transcript = conversation.get('transcript') or []
    profile_answers = ((snapshot.get('profile') or {}).get('answers')) or []
    frames = [
        ('Load one official packet', [f"Primary packet: {packet.get('packet_title', 'Unknown packet')}", 'Exactly one packet per workspace.', 'Original packet preserved with page-level source segments.'], 'Stage 1 — ingest + segmentation'),
        ('Extract contests and issues', [f"Contests extracted: {len(snapshot.get('contests', []))}", f"Issue cues extracted: {len(snapshot.get('issues', []))}", 'Structured records created through the tool bus.'], 'Stage 2 — packet structure'),
        ('Build the conversation backbone', [f"Conversation nodes: {len(snapshot.get('questions', []))}", 'Rapport starts first, then packet priorities, then review, then report confirmation.', 'The backbone is ready before the first user question is asked.'], 'Stage 3 — backbone'),
        ('Walk the guided conversation', [f"Transcript turns: {len(transcript)}", f"Progress: {progress.get('answered_count', 0)} answered, {progress.get('remaining_count', 0)} left.", 'Progress and “why this?” stay dynamic from live session state.'], 'Stage 4 — conversation'),
        ('Capture explicit answers and user factors', [f"Profile answers: {len(profile_answers)}", f"Supplemental factors: {len(snapshot.get('notes', []))}", 'Weights, red lines, and user-introduced factors remain inspectable and provenance-bearing.'], 'Stage 5 — memory'),
        ('Trace provenance and compare options', [f"Artifact types: {json.dumps(snapshot.get('artifact_summary', {}).get('artifact_counts', {}), sort_keys=True)}", f"Comparisons generated: {len(snapshot.get('comparisons', []))}", 'Per-issue alignment, conflict, and insufficiency remain visible.'], 'Stage 6 — provenance + comparison'),
        ('Export and play it back', [f"Exports available: {', '.join(x['name'] for x in snapshot.get('exports', [])) or 'none'}", f"Speech media: {', '.join(x['name'] for x in snapshot.get('media', [])) or 'none'}", 'This media run is generated from app artifacts, not a manual screen recording.'], 'Stage 7 — report + speech'),
    ]
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        for index, (title, bullets, footer) in enumerate(frames):
            _frame(title, bullets, footer, tmp / f'frame-{index:03d}.png')
        output = media_dir / output_name
        cmd = ['ffmpeg', '-y', '-framerate', '1', '-i', str(tmp / 'frame-%03d.png'), '-vf', 'format=yuv420p', str(output)]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    store.write_artifact(workspace_id, 'media-script', 'default-demo-script', {
        'id': 'media-script:default-demo',
        'origin_class': 'system-derived',
        'summary': 'Deterministic demo script rendered from workspace artifacts.',
        'parents': ['packet:primary'],
        'source_refs': ['packet:primary'],
    }, body='# Demo script\n\n- Render packet ingest\n- Render extraction\n- Render conversation backbone\n- Render conversational progress\n- Render fit, export, and speech playback\n')
    store.write_artifact(workspace_id, 'media-run', 'default-demo-run', {
        'id': 'media-run:default-demo',
        'origin_class': 'system-derived',
        'summary': 'Rendered reproducible MP4 demo output from saved artifacts.',
        'blob_path': str(output.relative_to(store.workspace_dir(workspace_id))),
        'parents': ['media-script:default-demo', 'packet:primary'],
        'source_refs': ['packet:primary'],
    }, body=f'# Media run\n\nOutput file: `{output.name}`\n')
    return output
