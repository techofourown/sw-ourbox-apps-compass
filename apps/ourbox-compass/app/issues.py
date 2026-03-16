from dataclasses import dataclass
import re

@dataclass(frozen=True)
class IssueCue:
    key: str
    label: str
    keywords: tuple[str, ...]

ISSUES = (
    IssueCue('education-funding', 'Education funding', ('school','college','education','district school board')),
    IssueCue('marriage-equality', 'Marriage equality', ('marriage',)),
    IssueCue('clean-water-climate', 'Clean water, wildfire, and climate resilience', ('water','wildfire','climate','natural lands')),
    IssueCue('affordable-housing', 'Affordable housing and infrastructure', ('housing','rent','infrastructure','homestead')),
    IssueCue('forced-labor', 'Forced labor / prison labor', ('involuntary servitude','incarcerated','forced labor')),
    IssueCue('minimum-wage', 'Minimum wage and labor standards', ('minimum wage','worker','labor','union')),
    IssueCue('health-care', 'Health care coverage and bodily autonomy', ('health care','medi-cal','medicaid','abortion')),
    IssueCue('energy-choice', 'Energy services, natural gas, and electrification', ('natural gas','electrification','utility','energy')),
    IssueCue('higher-ed', 'Higher education governance', ('board of regents','higher education','state university')),
    IssueCue('taxes', 'Taxes and exemptions', ('tax','exemption','property')),
)

def clean_text(text: str) -> str:
    return re.sub(r'\s+', ' ', str(text or '')).strip()

def infer_issue_label(*texts: str) -> str:
    haystack = clean_text(' '.join(texts)).lower()
    for cue in ISSUES:
        if any(k in haystack for k in cue.keywords):
            return cue.label
    text = clean_text(' '.join(texts))
    return text[:80].rstrip(' .;:') or 'Packet-specific civic question'
