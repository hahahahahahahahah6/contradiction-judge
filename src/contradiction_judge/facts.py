"""Conservative, rule-based extraction of normalized memory facts."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Fact:
    attribute: str
    kind: str
    value: object
    raw: str


_MONTHS = {name: i for i, names in enumerate(((), ('january', 'jan'), ('february', 'feb'), ('march', 'mar'), ('april', 'apr'), ('may',), ('june', 'jun'), ('july', 'jul'), ('august', 'aug'), ('september', 'sep', 'sept'), ('october', 'oct'), ('november', 'nov'), ('december', 'dec'))) for name in names}
_MONTH = '(?:' + '|'.join(sorted(_MONTHS, key=len, reverse=True)) + r')\.?'
_ONES = ('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen').split()
_TENS = ('twenty thirty forty fifty sixty seventy eighty ninety').split()
_NUMBER = r'(?:\d+(?:\.\d+)?|' + '|'.join(_TENS) + r')(?:[- ](?:' + '|'.join(_ONES[1:10]) + r'))?|(?:' + '|'.join(_ONES) + r')'
_NUMBER = '(?:' + _NUMBER + ')'
_END = r'(?=\s*(?:[.!?;,]|$))'
_AGE = re.compile(r'\b(i am|i\'m|my age is)\s+(' + _NUMBER + r')(?:\s+(years?\s*old|yrs?\s*old|y\.?o\.?|months?\s*old|days?\s*old)|' + _END + r')', re.I)
_DATE = re.compile(r'\b(?:birthday(?:\s+is)?|born(?:\s+on)?|date of birth(?:\s+is)?)\s+((?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{4}|' + _MONTH + r'\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?|\d{1,2}(?:st|nd|rd|th)?\s+' + _MONTH + r'(?:\s+\d{4})?))', re.I)
_NAME = re.compile(r'\bmy name is\s+([a-z][a-z\'\-]*(?:\s+(?!(?:and|but|who|and|i|i\'m|i\'ve|my)\b)[a-z][a-z\'\-]*){0,3})', re.I)
_LOCATION = re.compile(r"\b(?:i live in|i'm from|i am from|my hometown is|i moved to)\s+([^.!?;,]+)", re.I)
_PREF = re.compile(r"\bi\s+(?:(really)\s+)?(?:(do not|don't|never)\s+)?(like|love|enjoy|dislike|hate|can't stand|detest)\s+([^.!?;]+)", re.I)
_ROLE = re.compile(r"\bi(?:'m| am)\s+(not\s+)?an?\s+([a-z][a-z ]{0,40}?)(?=\s*[.!?;,]|$)", re.I)
_COLOR = re.compile(r'\bmy favou?rite color is\s+([a-z]+)', re.I)
_EMPLOYER = re.compile(r'\bi work at\s+([^.!?;,]+)', re.I)
_MARITAL = re.compile(r"\bi(?:'m| am)\s+(not\s+)?(married|single)\b", re.I)
_CHILDREN = re.compile(r'\bi have\s+(' + _NUMBER + r')\s+(?:kids|children)\b', re.I)


def _norm(text):
    return re.sub(r'\s+', ' ', text.strip().strip('.,!?;:').lower())


def _number(text):
    try:
        return float(text)
    except ValueError:
        parts = text.lower().replace('-', ' ').split()
        if parts[0] in _ONES:
            return float(_ONES.index(parts[0]))
        return float((_TENS.index(parts[0]) + 2) * 10 + (_ONES.index(parts[1]) if len(parts) > 1 else 0))


def _parse_date(text):
    text = text.strip()
    iso = re.fullmatch(r'(\d{4})-(\d{1,2})-(\d{1,2})', text)
    us = re.fullmatch(r'(\d{1,2})/(\d{1,2})/(\d{4})', text)
    md = re.fullmatch(r'(' + _MONTH + r')\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?', text, re.I)
    dm = re.fullmatch(r'(\d{1,2})(?:st|nd|rd|th)?\s+(' + _MONTH + r')(?:\s+(\d{4}))?', text, re.I)
    if iso:
        y, mo, day = map(int, iso.groups())
    elif us:
        mo, day, y = map(int, us.groups())
    elif md:
        mo, day, y = _MONTHS[md.group(1).lower().rstrip('.')], int(md.group(2)), int(md.group(3)) if md.group(3) else None
    elif dm:
        mo, day, y = _MONTHS[dm.group(2).lower().rstrip('.')], int(dm.group(1)), int(dm.group(3)) if dm.group(3) else None
    else:
        return None
    try:
        date(y if y is not None else 2000, mo, day)
    except ValueError:
        return None
    return f'{y:04d}-{mo:02d}-{day:02d}' if y is not None else f'{mo:02d}-{day:02d}'


def extract_facts(text: str) -> list[Fact]:
    facts = []
    for m in _AGE.finditer(text or ''):
        amount = _number(m.group(2))
        unit = (m.group(3) or '').lower()
        if unit.startswith('month'):
            amount /= 12
        elif unit.startswith('day'):
            amount /= 365.25
        facts.append(Fact('person.age', 'numeric', round(amount, 6), m.group(0)))
    for m in _DATE.finditer(text or ''):
        value = _parse_date(m.group(1))
        if value:
            facts.append(Fact('person.birthday', 'date', value, m.group(0)))
    for pattern, attribute in ((_NAME, 'person.name'), (_LOCATION, 'person.location'), (_COLOR, 'person.favorite_color'), (_EMPLOYER, 'person.employer')):
        for m in pattern.finditer(text or ''):
            facts.append(Fact(attribute, 'text', _norm(m.group(1)), m.group(0)))
    for m in _PREF.finditer(text or ''):
        negative = m.group(3).lower() in ('dislike', 'hate', "can't stand", 'detest')
        if m.group(2) and negative:
            continue
        polarity = -1 if negative or m.group(2) else 1
        topics = re.split(r'\s*,\s*|\s+and\s+', m.group(4), flags=re.I)
        for topic in topics:
            topic = re.sub(r'\s+(?:anymore|now)\s*$', '', topic, flags=re.I)
            topic = _norm(topic)
            if topic:
                facts.append(Fact('pref:' + topic, 'polarity', polarity, m.group(0)))
    for m in _ROLE.finditer(text or ''):
        facts.append(Fact('role:' + _norm(m.group(2)), 'polarity', -1 if m.group(1) else 1, m.group(0)))
    for m in _MARITAL.finditer(text or ''):
        status = m.group(2).lower()
        if m.group(1):
            # Only the explicit opposite is inferred for this binary vocabulary.
            status = 'not_' + status
        facts.append(Fact('person.marital_status', 'text', status, m.group(0)))
    for m in _CHILDREN.finditer(text or ''):
        facts.append(Fact('person.children', 'numeric', _number(m.group(1)), m.group(0)))
    unique = {}
    for fact in facts:
        unique.setdefault((fact.attribute, fact.kind, fact.value), fact)
    return list(unique.values())
