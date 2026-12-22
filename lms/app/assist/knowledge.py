"""Course knowledge for the assistant: keyword retrieval over the course's OPEN weeks (CPU only, no embeddings, no vector
database). Sources are published learning material only: the course's own week content, or the repository week pages.
Never quiz files, answer keys, submissions, feedback or staff notes."""
import os
import re

from .. import config, policy

WORD = re.compile(r'[A-Za-zঀ-৿]{3,}')
STOP = set('the and for with that this from what which when where how are was were you your have has into about there their '
           'will can does did not but all any its our out who why use using used one two'.split())


def _terms(text):
    return {w.lower() for w in WORD.findall(text or '') if w.lower() not in STOP}


def sections(db, course_id):
    from ..routes.materials import week_content
    out = []
    wc = week_content(db, course_id)
    if wc:
        for w, d in sorted(wc.items(), key=lambda kv: int(kv[0])):
            if not policy.week_open(int(w)):
                continue
            for field in ('intro', 'objectives', 'lecture', 'reading', 'tutorial', 'practical', 'team'):
                v = d.get(field)
                txt = '\n'.join(v) if isinstance(v, list) else str(v or '')
                if txt.strip():
                    out.append({'title': f'Week {w}: {d.get("title", "")} ({field})', 'text': txt, 'url': f'/materials/week/{w}'})
        from ..models import Course
        c = db.get(Course, course_id)
        if not (c and (c.settings or {}).get('sync_repo')):       # 2.9: a repository course also searches its full week pages
            return out
    base = os.path.join(config.CONTENT_DIR, 'weeks')
    if not os.path.isdir(base):
        return out
    for name in sorted(os.listdir(base)):
        m = re.match(r'week-(\d+)$', name)
        if not m or not policy.week_open(int(m.group(1))):
            continue
        for fn in ('README.md', 'details.md'):
            p = os.path.join(base, name, fn)
            if not os.path.isfile(p):
                continue
            for part in re.split(r'\n(?=#{2,3} )', open(p, encoding='utf-8').read()):
                head = part.strip().splitlines()[0].lstrip('# ').strip() if part.strip() else ''
                out.append({'title': f'Week {int(m.group(1))}: {head}', 'text': part.strip(), 'url': f'/student/week/{int(m.group(1))}'})
    return out


def search(db, course_id, question, k=3, limit=900):
    q = _terms(question)
    if not q:
        return []
    scored = []
    for s in sections(db, course_id):
        t = _terms(s['title'] + ' ' + s['text'])
        score = len(q & t) + 2 * len(q & _terms(s['title']))
        if score:
            scored.append((score, s))
    scored.sort(key=lambda x: -x[0])
    return [{'id': f'S{n + 1}', 'title': s['title'], 'url': s['url'], 'text': s['text'][:limit]} for n, (_, s) in enumerate(scored[:k])]
