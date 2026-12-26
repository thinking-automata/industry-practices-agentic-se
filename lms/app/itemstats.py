"""2.18.0: item analysis and selective regrade for graded quizzes.

Item analysis (from 3 counted attempts, preview accounts left out), per question:
- difficulty: the share of students who answered it fully correctly (the "p-value"; higher = easier);
- discrimination: the upper-lower index D = p(top third) - p(bottom third), the thirds ranked by the attempt's total
  percentage (with a random pool only the students who got the question count in each third);
- for choice questions, how many picked each option (the correct ones marked).
Flags: too easy (above 90%), too hard (below 20%), negative discrimination (the weaker students did better).

Selective regrade: after the teacher fixes one question's key or points in the quiz, that question is marked again in every
attempt that has it, from the answer the student gave. A teacher's own mark on that answer (a manual override) is kept. Totals
are recomputed, the regrade is audited, and when results are visible to students each student whose mark changed gets one notice.
"""
from sqlalchemy import select

from . import logic, quizfmt
from .models import Attempt, User

MIN_ATTEMPTS = 3
EASY, HARD = 90, 20


def _counted(db, quiz):
    return list(db.scalars(select(Attempt).join(User, User.id == Attempt.user_id).where(
        Attempt.quiz_id == quiz.id, logic.graded_attempt_filter(), User.is_preview.is_(False))))


def _full(ans):
    return ans.max_points > 0 and ans.points >= ans.max_points - 1e-9


def analyse(db, quiz):
    """{'n': attempts, 'ready': bool, 'items': [...]} in the order of the quiz's questions."""
    atts = [a for a in _counted(db, quiz) if a.status != 'in_progress']
    out = {'n': len(atts), 'ready': len(atts) >= MIN_ATTEMPTS, 'items': []}
    if not out['ready']:
        return out
    ranked = sorted(atts, key=lambda a: a.percent)
    k = max(1, len(ranked) // 3)
    low, high = {a.id for a in ranked[:k]}, {a.id for a in ranked[-k:]}
    by_q = {}
    for a in atts:
        for ans in a.answers:
            by_q.setdefault(ans.question_id, []).append((a, ans))
    for q in (quiz.content or {}).get('questions') or []:
        rows = [(a, x) for a, x in by_q.get(q['id'], []) if not (x.status == 'manual' and x.manual_points is None)]
        n = len(rows)
        item = {'q': q, 'n': n, 'type': quizfmt.qtype(q), 'difficulty': None, 'mean': None, 'discrimination': None, 'options': None, 'flags': []}
        if n:
            item['difficulty'] = round(100 * sum(1 for _, x in rows if _full(x)) / n)
            item['mean'] = round(100 * sum(x.points for _, x in rows) / max(sum(x.max_points for _, x in rows), 1e-9))
            top = [x for a, x in rows if a.id in high]
            bot = [x for a, x in rows if a.id in low]
            if top and bot:
                item['discrimination'] = round(sum(_full(x) for x in top) / len(top) - sum(_full(x) for x in bot) / len(bot), 2)
            if item['type'] in ('single', 'multiple', 'true_false'):
                item['options'] = _options(q, [x.response for _, x in rows])
            if item['difficulty'] > EASY:
                item['flags'].append('too easy')
            if item['difficulty'] < HARD:
                item['flags'].append('too hard')
            if item['discrimination'] is not None and item['discrimination'] < 0:
                item['flags'].append('negative discrimination')
        out['items'].append(item)
    return out


def _options(q, responses):
    t = quizfmt.qtype(q)
    if t == 'true_false':
        labels, right = [('True', True), ('False', False)], {q.get('answer')}
        return [{'label': lab, 'n': sum(1 for r in responses if r is v), 'correct': v in right} for lab, v in labels]
    right = set(q['answer']) if t == 'multiple' else {q.get('answer')}
    counts = [0] * len(q.get('options') or [])
    blank = 0
    for r in responses:
        picks = r if isinstance(r, list) else ([r] if r is not None else [])
        if not picks:
            blank += 1
        for i in picks:
            if isinstance(i, int) and 0 <= i < len(counts):
                counts[i] += 1
    rows = [{'label': o, 'n': counts[i], 'correct': i in right} for i, o in enumerate(q.get('options') or [])]
    if blank:
        rows.append({'label': '(no answer)', 'n': blank, 'correct': False})
    return rows


def regrade(db, quiz, question_id):
    """Mark one question again in every attempt that has it, with the quiz's current version of the question.
    Returns {'attempts': n touched, 'changed': [(attempt, before, after)], 'kept_manual': n}."""
    q = next((x for x in (quiz.content or {}).get('questions') or [] if x.get('id') == question_id), None)
    if q is None:
        raise ValueError('no such question')
    res = {'attempts': 0, 'changed': [], 'kept_manual': 0}
    for a in db.scalars(select(Attempt).where(Attempt.quiz_id == quiz.id, Attempt.status != 'in_progress')):
        ans = next((x for x in a.answers if x.question_id == question_id), None)
        if ans is None:
            continue
        before = a.score
        snap = dict(a.snapshot or {})
        snap['questions'] = [q if x.get('id') == question_id else x for x in snap.get('questions') or []]
        a.snapshot = snap
        r = quizfmt.grade_question(q, ans.response)
        ans.max_points = r['max']
        if quizfmt.qtype(q) == 'open':
            ans.status = ans.status if ans.manual_points is not None else r['status']
        else:
            ans.auto_points, ans.status = r['points'], r['status']
            if ans.manual_points is not None:
                res['kept_manual'] += 1
        a.auto_points = round(sum(x.auto_points for x in a.answers), 2)
        a.max_score = round(sum(x.max_points for x in a.answers), 2)
        logic.recompute(a)
        res['attempts'] += 1
        if abs((a.score or 0) - (before or 0)) > 1e-9:
            res['changed'].append((a, before, a.score))
    return res
