from __future__ import annotations
from pathlib import Path
from typing import Any
import json

from docx import Document
from docx.shared import Inches, Pt
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .artifact_store import ArtifactStore


def _clean(value: str) -> str:
    text = str(value)
    return ''.join(ch for ch in text if ch == '\n' or ch == '\t' or ord(ch) >= 32)



def sections(payload: dict[str, Any]) -> list[dict[str, Any]]:
    packet = payload.get('packet') or {}
    conversation = (payload.get('conversation') or {}).get('session') or {}
    progress = (payload.get('conversation') or {}).get('progress') or {}
    explicit_answers = (payload.get('profile') or {}).get('answers', [])
    out = [
        {
            'title': 'Packet and scope',
            'paragraphs': [
                f"Primary packet: {packet.get('packet_title', 'Unknown')}",
                f"Source file: {packet.get('filename', 'Unknown')}",
                f"Pages: {packet.get('page_count', 'Unknown')}",
                f"Contests extracted: {len(payload.get('contests', []))}",
                f"Issue cues extracted: {len(payload.get('issues', []))}",
            ],
        },
        {
            'title': 'Biography memory',
            'paragraphs': [
                conversation.get('biography_memory') or 'No biography memory captured.',
                f"Conversation progress at export: {progress.get('answered_count', 0)} answered of {progress.get('total_count', 0)} total.",
            ]
            or ['No biography memory captured.'],
        },
        {
            'title': 'Explicit packet-priority answers',
            'paragraphs': [
                f"{a['label']}: preference={a.get('preference', 'no_opinion')}, weight={a.get('weight', 0)}, red_line={bool(a.get('red_line'))}. {a.get('reason_text', '')}".strip()
                for a in explicit_answers
            ]
            or ['No explicit packet-priority answers captured.'],
        },
        {
            'title': 'Supplemental user factors',
            'paragraphs': [
                f"{n['label']} — {n['evidence_state']}: {n.get('text', '')}".strip()
                for n in payload.get('notes', [])
            ]
            or ['No supplemental user factors.'],
        },
    ]
    fits = {item['id']: item for item in payload.get('fits', [])}
    for comp in payload.get('comparisons', []):
        contest_name = next((c['name'] for c in payload.get('contests', []) if c['id'] == comp['contest_id']), comp['contest_id'])
        paras = [comp.get('summary', '')]
        for row in comp.get('rows', []):
            paras.append(f"{row['option_name']}: score {row['score']:.1f}" + ('; red-line conflict' if row.get('disqualified') else ''))
            fit = fits.get(row['fit_id'], {})
            for frow in fit.get('rows', []):
                paras.append(f"  - {frow['issue_label']}: {frow['alignment']} ({frow['evidence_state']}) — {frow['position']}")
        out.append({'title': contest_name, 'paragraphs': paras or ['No comparison generated.']})
    out.append({'title': 'Provenance appendix', 'paragraphs': [json.dumps(payload.get('artifact_summary', {}).get('artifact_counts', {}), sort_keys=True)]})
    return out


def export_pdf(store: ArtifactStore, workspace_id: str, payload: dict[str, Any], path: Path) -> None:
    styles = getSampleStyleSheet()
    title = ParagraphStyle('Title', parent=styles['Title'], fontName='Helvetica-Bold', fontSize=24, leading=28, textColor=colors.HexColor('#16324f'))
    h2 = ParagraphStyle('H2', parent=styles['Heading2'], fontName='Helvetica-Bold', fontSize=15, leading=19, textColor=colors.HexColor('#16324f'), spaceBefore=12, spaceAfter=6)
    body = ParagraphStyle('Body', parent=styles['BodyText'], fontName='Helvetica', fontSize=10.5, leading=14)
    doc = SimpleDocTemplate(str(path), pagesize=letter, leftMargin=0.78 * inch, rightMargin=0.78 * inch, topMargin=0.75 * inch, bottomMargin=0.75 * inch)
    story = [Paragraph('Compass personalized voter guide report', title), Spacer(1, 0.1 * inch)]
    packet = payload.get('packet') or {}
    table = Table(
        [
            ['Packet', packet.get('packet_title', 'Unknown')],
            ['Contests', str(len(payload.get('contests', [])))],
            ['Issues', str(len(payload.get('issues', [])))],
            ['Exports', str(max(1, len(payload.get('exports', []))))],
        ],
        colWidths=[1.2 * inch, 4.6 * inch],
    )
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#eef4fb')),
        ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#a8bfd8')),
        ('INNERGRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#c9d8e7')),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 7),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
    ]))
    story.append(table)
    story.append(Spacer(1, 0.14 * inch))
    for sec in sections(payload):
        story.append(Paragraph(sec['title'], h2))
        for para in sec['paragraphs']:
            safe = _clean(str(para)).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            story.append(Paragraph(safe, body))
    doc.build(story)


def export_docx(store: ArtifactStore, workspace_id: str, payload: dict[str, Any], path: Path) -> None:
    doc = Document()
    section = doc.sections[0]
    section.left_margin = Inches(0.8)
    section.right_margin = Inches(0.8)
    section.top_margin = Inches(0.75)
    section.bottom_margin = Inches(0.75)
    doc.styles['Normal'].font.name = 'Arial'
    doc.styles['Normal'].font.size = Pt(10.5)
    doc.add_heading(_clean('Compass personalized voter guide report'), level=0)
    packet = payload.get('packet') or {}
    doc.add_paragraph(_clean(packet.get('packet_title', 'Unknown packet')))
    for sec in sections(payload):
        doc.add_heading(_clean(sec['title']), level=1)
        for para in sec['paragraphs']:
            doc.add_paragraph(_clean(str(para)))
    doc.save(path)


def generate_exports(store: ArtifactStore, workspace_id: str, payload: dict[str, Any]) -> dict[str, str]:
    exports_dir = store.exports_dir(workspace_id)
    pdf_path = exports_dir / 'compass-report.pdf'
    docx_path = exports_dir / 'compass-report.docx'
    export_pdf(store, workspace_id, payload, pdf_path)
    export_docx(store, workspace_id, payload, docx_path)
    parents = [a.id for a in ([store.latest(workspace_id, 'profile')] + store.list_artifacts(workspace_id, 'comparison') + store.list_artifacts(workspace_id, 'fit')) if a]
    for fmt, path in [('pdf', pdf_path), ('docx', docx_path)]:
        store.write_artifact(
            workspace_id,
            'report',
            'report-' + fmt,
            {
                'id': f'report:{fmt}',
                'format': fmt,
                'origin_class': 'system-derived',
                'blob_path': str(path.relative_to(store.workspace_dir(workspace_id))),
                'packet_id': 'packet:primary',
                'parents': parents,
                'source_refs': ['packet:primary'],
                'summary': f'Point-in-time {fmt.upper()} export.',
            },
            body=f"# Report export ({fmt.upper()})\n\nFile: `{path.name}`\n",
        )
    return {'pdf_path': str(pdf_path), 'docx_path': str(docx_path)}
