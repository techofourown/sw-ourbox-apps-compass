from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Callable
import re

from .issues import infer_issue_label

ToolHandler = Callable[[dict[str, Any]], dict[str, Any]]

@dataclass
class ToolDefinition:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler

class ToolBus:
    def __init__(self) -> None:
        self.tools: dict[str, ToolDefinition] = {}
        self.trace: list[dict[str, Any]] = []

    def register(self, tool: ToolDefinition) -> None:
        self.tools[tool.name] = tool

    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        result = self.tools[name].handler(arguments)
        self.trace.append({'tool': name, 'arguments': arguments, 'result': result})
        return result

class HeuristicRuntime:
    def extract(self, packet_title: str, filename: str, pages: list[dict[str, Any]], bus: ToolBus) -> dict[str, Any]:
        seen = set()

        def sref(page: int) -> list[str]:
            return [f'segment:page-{page:03d}']

        for page in pages:
            n = int(page['page_number'])
            lines = [re.sub(r'\s+', ' ', line).strip(' \t•') for line in page['text'].splitlines() if line.strip()]

            i = 0
            while i < len(lines):
                line = lines[i]
                code = None
                title = None
                if re.fullmatch(r'\d+[A-Za-z]?', line) and i + 1 < len(lines) and len(lines[i + 1]) > 10:
                    code = f'Proposition {line}'
                    title = lines[i + 1]
                elif re.match(r'^(Initiative Measure No\.\s*\d+[A-Za-z]?)$', line, re.I):
                    code = line
                    title = lines[i + 1] if i + 1 < len(lines) else line
                elif re.match(r'^(State Question No\.\s*\d+[A-Za-z]?)$', line, re.I):
                    code = line
                    title = lines[i + 1] if i + 1 < len(lines) else line
                elif re.match(r'^(No\.\s*\d+)$', line, re.I) and i + 2 < len(lines) and 'constitutional amendment' in lines[i + 1].lower():
                    code = line
                    title = lines[i + 2]
                elif re.match(r'^(Measure\s+\d+[A-Za-z]?)$', line, re.I):
                    code = line
                    title = lines[i + 1] if i + 1 < len(lines) else line
                elif re.match(r'^(Proposition\s+\d+[A-Za-z]?)[ :]+(.+)$', line, re.I):
                    m = re.match(r'^(Proposition\s+\d+[A-Za-z]?)[ :]+(.+)$', line, re.I)
                    if m:
                        code = m.group(1)
                        title = m.group(2)

                if code and title:
                    slug = re.sub(r'[^a-z0-9]+', '-', f'{filename}-{code}'.lower()).strip('-')[:72]
                    if slug not in seen:
                        seen.add(slug)
                        summary = ' '.join(lines[i + 1:i + 5])
                        contest_id = bus.call('record_contest', {
                            'slug': slug,
                            'contest_name': f'{code}: {title}',
                            'contest_kind': 'measure',
                            'page': n,
                            'source_refs': sref(n),
                            'summary': summary,
                        })['artifact_id']
                        issue_label = infer_issue_label(title, summary)
                        issue_id = bus.call('record_issue', {
                            'slug': issue_label,
                            'issue_label': issue_label,
                            'page': n,
                            'parents': [contest_id],
                            'source_refs': sref(n),
                            'summary': summary or title,
                        })['artifact_id']
                        yes_id = bus.call('record_option', {
                            'slug': slug + '-yes',
                            'contest_id': contest_id,
                            'option_name': 'Yes',
                            'option_kind': 'measure-response',
                            'page': n,
                            'source_refs': sref(n),
                            'summary': f'Vote Yes on {code}',
                        })['artifact_id']
                        no_id = bus.call('record_option', {
                            'slug': slug + '-no',
                            'contest_id': contest_id,
                            'option_name': 'No',
                            'option_kind': 'measure-response',
                            'page': n,
                            'source_refs': sref(n),
                            'summary': f'Vote No on {code}',
                        })['artifact_id']
                        bus.call('record_stance', {
                            'slug': slug + '-yes-stance',
                            'option_id': yes_id,
                            'issue_label': issue_label,
                            'position': f'Supports enacting {title}',
                            'evidence_state': 'packet-supported',
                            'source_class': 'packet-derived',
                            'parents': [contest_id, issue_id],
                            'source_refs': sref(n),
                        })
                        bus.call('record_stance', {
                            'slug': slug + '-no-stance',
                            'option_id': no_id,
                            'issue_label': issue_label,
                            'position': f'Opposes or rejects {title}',
                            'evidence_state': 'packet-supported',
                            'source_class': 'packet-derived',
                            'parents': [contest_id, issue_id],
                            'source_refs': sref(n),
                        })
                i += 1

            for idx, line in enumerate(lines):
                ll = line.lower()
                if len(line) > 36 or not ('vote for' in ll or 'vote for one' in ll or 'vote por' in ll or 'vote pou' in ll):
                    continue
                heading = None
                for back in range(max(0, idx - 3), idx):
                    candidate = lines[back].strip()
                    if candidate and len(candidate.split()) <= 8 and (candidate.upper() == candidate or candidate.title() == candidate):
                        heading = candidate if heading is None else heading + ' ' + candidate
                if not heading:
                    continue
                slug = re.sub(r'[^a-z0-9]+', '-', heading.lower()).strip('-')[:72]
                if slug in seen:
                    continue
                seen.add(slug)
                contest_id = bus.call('record_contest', {
                    'slug': slug,
                    'contest_name': heading,
                    'contest_kind': 'candidate',
                    'page': n,
                    'source_refs': sref(n),
                    'summary': f'Candidate contest on page {n}.',
                })['artifact_id']
                names = []
                for item in lines[idx + 1:idx + 10]:
                    if len(item) > 48 or re.search(r'vote for|state question|initiative measure|constitutional amendment|official sample ballot', item, re.I):
                        break
                    if re.search(r'[A-Za-z]', item) and not re.fullmatch(r'[A-Z]{2,5}\s*\d*', item) and not item.lower().startswith(('rep', 'dem', 'nonpartisan', 'judge', 'no.')):
                        names.append(item)
                for name in names[:6]:
                    oid = bus.call('record_option', {
                        'slug': slug + '-' + name,
                        'contest_id': contest_id,
                        'option_name': name,
                        'option_kind': 'candidate',
                        'page': n,
                        'source_refs': sref(n),
                        'summary': f'Candidate option: {name}',
                    })['artifact_id']
                    bus.call('record_stance', {
                        'slug': slug + '-' + name + '-insufficient',
                        'option_id': oid,
                        'issue_label': 'Candidate issue positions',
                        'position': 'Insufficient issue-specific evidence in the packet excerpt used for this contest option.',
                        'evidence_state': 'insufficient-evidence',
                        'source_class': 'packet-derived',
                        'parents': [contest_id],
                        'source_refs': sref(n),
                    })

        bus.call('record_stage_summary', {
            'slug': 'packet-structure-' + filename,
            'stage_name': 'packet-structure-extraction',
            'summary': f'Extracted packet structure from {packet_title}.',
            'source_refs': ['packet:primary'],
        })
        return {'trace': bus.trace}

    def questionnaire(self, workspace_name: str, issues: list[dict[str, Any]], notes: list[dict[str, Any]], bus: ToolBus) -> dict[str, Any]:
        qid = bus.call('record_questionnaire', {
            'slug': workspace_name,
            'summary': f'Packet-grounded questionnaire with {len(issues)} issue prompts and {len(notes)} user factors.',
            'parents': [x['id'] for x in issues] + [x['id'] for x in notes],
            'source_refs': sorted({r for x in issues + notes for r in x.get('source_refs', [])}),
        })['artifact_id']
        seen = set()
        for item in issues + notes:
            label = item['label']
            if label in seen:
                continue
            seen.add(label)
            prompt = (
                f"How important is {label.lower()} for you in this packet?"
                if item.get('kind') != 'note'
                else f"You added '{label}'. Should Compass actively consider it when comparing options?"
            )
            bus.call('record_question', {
                'slug': label,
                'questionnaire_id': qid,
                'question_label': label,
                'prompt': prompt,
                'parents': [qid, item['id']],
                'source_refs': item.get('source_refs', []),
            })
        bus.call('record_stage_summary', {
            'slug': 'questionnaire-' + workspace_name,
            'stage_name': 'questionnaire-generation',
            'summary': f'Generated {len(seen)} question prompts.',
            'parents': [qid],
            'source_refs': [],
        })
        return {'trace': bus.trace}

    def fit(self, workspace_name: str, contests: list[dict[str, Any]], stances: list[dict[str, Any]], profile: dict[str, Any], bus: ToolBus) -> dict[str, Any]:
        answer_map = {item['label']: item for item in profile['answers']}
        fit_ids = []
        for contest in contests:
            contest_fit_rows = []
            for option in contest['options']:
                option_stances = [s for s in stances if s['option_id'] == option['id']] or [{
                    'issue_label': 'Candidate issue positions',
                    'position': 'No stance data available.',
                    'evidence_state': 'insufficient-evidence',
                    'source_class': 'packet-derived',
                    'source_refs': option.get('source_refs', []),
                }]
                fit_rows = []
                score = 0.0
                disqualified = False
                for stance in option_stances:
                    issue = stance['issue_label']
                    ans = answer_map.get(issue)
                    alignment = 'insufficient-evidence'
                    contribution = 0.0
                    if ans and stance['evidence_state'] != 'insufficient-evidence':
                        supports = any(k in stance['position'].lower() for k in ['support', 'enacting', 'protect', 'expand', 'increase', 'allow', 'provide'])
                        pref = ans.get('preference', 'no_opinion')
                        weight = float(ans.get('weight', 0))
                        if pref == 'support':
                            alignment = 'alignment' if supports else 'conflict'
                        elif pref == 'oppose':
                            alignment = 'conflict' if supports else 'alignment'
                        else:
                            alignment = 'no-opinion'
                        contribution = weight if alignment == 'alignment' else (-weight if alignment == 'conflict' else 0.0)
                        score += contribution
                        if alignment == 'conflict' and ans.get('red_line'):
                            disqualified = True
                    fit_rows.append({
                        'issue_label': issue,
                        'alignment': alignment,
                        'contribution': contribution,
                        'position': stance['position'],
                        'evidence_state': stance['evidence_state'],
                        'source_class': stance['source_class'],
                        'source_refs': stance.get('source_refs', []),
                    })
                fid = bus.call('record_fit', {
                    'slug': contest['slug'] + '-' + option['slug'],
                    'contest_id': contest['id'],
                    'option_id': option['id'],
                    'score': score,
                    'disqualified': disqualified,
                    'rows': fit_rows,
                    'summary': f'Score {score:.1f}.' + (' Red-line conflict present.' if disqualified else ''),
                    'parents': [profile['artifact_id'], contest['id'], option['id']] + [s.get('artifact_id') for s in option_stances if s.get('artifact_id')],
                    'source_refs': sorted({r for row in fit_rows for r in row.get('source_refs', [])}),
                })['artifact_id']
                fit_ids.append(fid)
                contest_fit_rows.append({'option_name': option['name'], 'fit_id': fid, 'score': score, 'disqualified': disqualified})
            bus.call('record_comparison', {
                'slug': contest['slug'],
                'contest_id': contest['id'],
                'summary': f"Comparison for {contest['name']} across {len(contest['options'])} options.",
                'rows': contest_fit_rows,
                'parents': [profile['artifact_id'], contest['id']] + fit_ids,
                'source_refs': contest.get('source_refs', []),
            })
        bus.call('record_stage_summary', {
            'slug': 'fit-generation-' + workspace_name,
            'stage_name': 'fit-generation',
            'summary': f'Generated {len(fit_ids)} fit records.',
            'parents': [profile['artifact_id']] + fit_ids,
            'source_refs': [],
        })
        return {'trace': bus.trace}
