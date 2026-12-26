"""Response schemas (version 1.0) and the central validator. AI output is untrusted: fields that fail are dropped, and the
caller shows the deterministic Layer 1 text instead. Facts (ids, numbers, links) always come from the LMS, never from the AI."""
import json
import re

SCHEMA_VERSION = '1.0'
_S = {'type': 'string'}

SUMMARY = {'type': 'object', 'additionalProperties': False, 'required': ['headline', 'summary', 'items'],
           'properties': {'headline': _S, 'summary': _S, 'warnings': {'type': 'array', 'items': _S},
                          'items': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
                                                               'required': ['taskId', 'explanation'],
                                                               'properties': {'taskId': _S, 'explanation': _S}}}}}
EXPLAIN = {'type': 'object', 'additionalProperties': False, 'required': ['headline', 'points'],
           'properties': {'headline': _S, 'points': {'type': 'array', 'items': _S}}}
CHAT = {'type': 'object', 'additionalProperties': False, 'required': ['answer', 'sourceIds', 'uncertain'],
        'properties': {'answer': _S, 'sourceIds': {'type': 'array', 'items': _S}, 'uncertain': {'type': 'boolean'}}}
RUBRIC = {'type': 'object', 'additionalProperties': False, 'required': ['criteria', 'overallFeedback'],
          'properties': {'overallFeedback': _S, 'uncertainties': {'type': 'array', 'items': _S},
                         'criteria': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
                                                                 'required': ['id', 'mark', 'evidence', 'feedback'],
                                                                 'properties': {'id': _S, 'mark': {'type': 'number'}, 'evidence': _S,
                                                                                'feedback': _S}}}}}
DRAFTS = {'type': 'object', 'required': ['questions'], 'properties': {'questions': {'type': 'array', 'items': {'type': 'object'}}}}
NOTICE_BN = {'type': 'object', 'required': ['title', 'body'], 'properties': {'title': {'type': 'string'}, 'body': {'type': 'string'}}}
SETUP = {'type': 'object', 'required': ['weeks'], 'properties': {'weeks': {'type': 'array'}, 'outcomes': {'type': 'array'}, 'copo': {'type': 'array'},
         'assessment': {'type': 'array'}, 'assignments': {'type': 'array'}, 'rubrics': {'type': 'array'}, 'about': {'type': 'object'}}}
RUBRIC_DRAFT = {'type': 'object', 'required': ['criteria'], 'properties': {'criteria': {'type': 'array', 'items': {'type': 'object'}}}}
TRANSLATE = {'type': 'object', 'required': ['body'], 'properties': {'title': {'type': 'string'}, 'body': {'type': 'string'}}}
BY_FEATURE = {'notice_bn': NOTICE_BN, 'drafts': DRAFTS, 'summary': SUMMARY, 'explain': EXPLAIN, 'planner': EXPLAIN, 'chat': CHAT, 'rubric': RUBRIC,
              'setup': SETUP, 'rubric_draft': RUBRIC_DRAFT, 'thread_sum': EXPLAIN, 'translate': TRANSLATE}      # 2.20.0

BN_DIGITS = str.maketrans('০১২৩৪৫৬৭৮৯', '0123456789')
NUM = re.compile(r'\d+(?:[.,:]\d+)*')
URL = re.compile(r'([a-z][a-z0-9+.-]{1,15}:\S|www\.|\]\(|\b[\w-]+\.(?:com|org|net|io|ai|dev|edu|gov|info|xyz|app|co|bd|uk|me|ly|gl)\b|//\w)', re.I)


def numbers(text):
    return {n.replace(',', '') for n in NUM.findall(str(text).translate(BN_DIGITS))}


WORDS = {w: str(i) for i, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen '
                                         'fifteen sixteen seventeen eighteen nineteen twenty'.split())}
WORDS.update({'thirty': '30', 'forty': '40', 'fifty': '50', 'hundred': '100'})


def fact_numbers(facts):
    """Numbers the LMS supplied, as digits or spelled out ("four components" allows 4)."""
    text = json.dumps(facts, ensure_ascii=False, default=str)
    return numbers(text) | {WORDS[w] for w in re.findall(r'[a-z]+', text.lower()) if w in WORDS}


def clean_text(value, limit, allowed_numbers):
    """A string field is kept only if it is a non-empty string within the length limit, contains no link, and every number
    in it is one the LMS supplied (an invented count or date makes it fail)."""
    if not isinstance(value, str):
        return None
    v = ' '.join(value.split())
    if not v or len(v) > limit or URL.search(v) or '<' in v:
        return None
    # list numbering ("1. … 2) …") adds no fact: it is not checked (2.5.7, live chat test)
    unlisted = re.sub(r'(^|[\s:;(])\d{1,2}[.)](?=\s)', r'\1', value.translate(BN_DIGITS))
    extra = {n for n in numbers(unlisted) if n not in allowed_numbers and not (n.isdigit() and int(n) <= 1)}
    return None if extra else v


def validate(feature, data, facts, ids=(), criteria=None):
    """Returns (clean dict or None, problems list). Never raises."""
    problems = []
    if not isinstance(data, dict):
        return None, ['not a JSON object']
    allowed = fact_numbers(facts)
    if feature == 'summary':
        head = clean_text(data.get('headline'), 200, allowed)
        summ = clean_text(data.get('summary'), 600, allowed)
        items = []
        for it in (data.get('items') or [])[:10]:
            if not isinstance(it, dict) or it.get('taskId') not in ids:
                problems.append('unknown task id dropped')
                continue
            ex = clean_text(it.get('explanation'), 300, allowed)
            if ex:
                items.append({'taskId': it['taskId'], 'explanation': ex})
            else:
                problems.append(f'explanation for {it["taskId"]} dropped')
        if not head or not summ:
            problems.append('headline or summary failed validation')
            return None, problems
        return {'headline': head, 'summary': summ, 'items': items}, problems
    if feature == 'notice_bn':
        # a translation of the administrator's own message: every number and every link must already be in it
        src = ' '.join(str(facts.get(k) or '') for k in ('title', 'body'))
        title = clean_text(data.get('title'), 200, allowed)
        body = data.get('body')
        if not title or not isinstance(body, str) or not body.strip() or len(body) > 12000 or '<' in body:
            return None, ['title or body failed validation']
        extra = {x for x in numbers(body.translate(BN_DIGITS)) if x not in allowed and not (x.isdigit() and int(x) <= 1)}
        links = {m.group(0) for m in re.finditer(r'https?://\S+', body)} - {m.group(0) for m in re.finditer(r'https?://\S+', src)}
        if extra or links:
            return None, ['a number or link that is not in the original message']
        return {'title': title, 'body': body.strip()}, problems
    if feature == 'drafts':
        # questions are checked one by one by quizfmt.validate_question (and the grounding check) in tasks._questions
        qs = data.get('questions')
        if not isinstance(qs, list) or not qs or not all(isinstance(q, dict) for q in qs):
            return None, ['no list of questions']
        return {'questions': qs[:20]}, problems
    if feature == 'setup':                 # 2.20.0: a draft that goes through the course import review (every check there applies)
        weeks = data.get('weeks')
        if not isinstance(weeks, list) or not weeks:
            return None, ['no weeks in the draft']
        out = {k: [x for x in (data.get(k) or []) if isinstance(x, dict)][:60] for k in ('weeks', 'outcomes', 'copo', 'assessment', 'assignments', 'rubrics')}
        out['about'] = {k: str(v)[:8000] for k, v in (data.get('about') or {}).items() if isinstance(v, str)} if isinstance(data.get('about'), dict) else {}
        if len(json.dumps(out)) > 200_000 or '<script' in json.dumps(out).lower():
            return None, ['the draft is too large or contains markup']
        return out, problems
    if feature == 'rubric_draft':
        crit = []
        for c in (data.get('criteria') or [])[:10]:
            if not isinstance(c, dict) or not str(c.get('name') or '').strip():
                continue
            lv = []
            for x in (c.get('levels') or [])[:5]:
                try:
                    lv.append({'points': float(x.get('points')), 'label': str(x.get('label') or 'Level')[:60], 'desc': str(x.get('desc') or '')[:500]})
                except (TypeError, ValueError, AttributeError):
                    continue
            if 2 <= len(lv) <= 5:
                crit.append({'name': str(c['name'])[:200], 'cos': [str(x).upper()[:4] for x in (c.get('cos') or []) if re.fullmatch(r'CO\d{1,2}', str(x).upper())],
                             'levels': sorted(lv, key=lambda v: -v['points'])})
        return ({'criteria': crit}, problems) if crit else (None, ['no usable criterion'])
    if feature == 'translate':
        body = data.get('body')
        if not isinstance(body, str) or not body.strip() or len(body) > 12000 or '<' in body:
            return None, ['no usable translation']
        bangla = bool(re.search('[\u0980-\u09FF]', body))
        target = str(facts.get('target') or '').lower()
        if (target == 'bangla' and not bangla) or (target == 'english' and len(re.findall('[\u0980-\u09FF]', body)) > len(body) / 3):
            return None, ['the reply is not in the target language']
        return {'title': str(data.get('title') or '')[:200], 'body': body.strip()}, problems
    if feature in ('explain', 'planner', 'thread_sum'):
        head = clean_text(data.get('headline'), 200, allowed)
        pts = [p for p in (clean_text(x, 300, allowed) for x in (data.get('points') or [])[:6]) if p]
        if not head or not pts:
            return None, ['explanation failed validation']
        return {'headline': head, 'points': pts}, problems
    if feature == 'chat':
        ans = clean_text(data.get('answer'), 1500, allowed)
        src = [s for s in (data.get('sourceIds') or []) if s in ids][:5]
        if not ans:
            return None, ['answer failed validation (empty, too long, a link, or a number the LMS did not supply)']
        return {'answer': ans, 'sourceIds': src, 'uncertain': bool(data.get('uncertain'))}, problems
    if feature == 'rubric':
        crit = {c['id']: c for c in (criteria or [])}
        out, seen = [], set()
        for c in (data.get('criteria') or []):
            if not isinstance(c, dict) or c.get('id') not in crit:
                problems.append('unknown criterion dropped')
                continue
            if c['id'] in seen:                                 # QA05 D5: one suggestion per criterion
                problems.append(f'{c["id"]}: repeated, dropped')
                continue
            seen.add(c['id'])
            try:
                m = float(c.get('mark'))
            except (TypeError, ValueError):
                problems.append(f'{c.get("id")}: mark is not a number')
                continue
            mx = float(crit[c['id']]['max'])
            if not 0 <= m <= mx:
                problems.append(f'{c["id"]}: mark {m:g} outside 0-{mx:g}, rejected')
                continue
            ev = clean_text(c.get('evidence'), 600, allowed | numbers(c.get('evidence', ''))) or ''
            fb = clean_text(c.get('feedback'), 400, allowed | numbers(c.get('feedback', ''))) or ''
            out.append({'id': c['id'], 'mark': round(m * 2) / 2, 'max': mx, 'evidence': ev, 'feedback': fb})
        missing = [k for k in crit if k not in {c['id'] for c in out}]
        if missing:
            problems.append('no valid suggestion for: ' + ', '.join(missing))
        sub_nums = allowed | numbers(json.dumps(facts, ensure_ascii=False, default=str))
        overall = clean_text(data.get('overallFeedback'), 800, sub_nums) or ''
        if data.get('overallFeedback') and not overall:
            problems.append('overall feedback dropped (link, markup or invented number)')
        unc = [u for u in (clean_text(x, 200, sub_nums) for x in (data.get('uncertainties') or [])[:5]) if u]
        return {'criteria': out, 'missing': missing, 'overall': overall, 'uncertainties': unc}, problems
    return None, ['unknown feature']
