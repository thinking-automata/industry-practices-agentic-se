"""AI-assisted rubric marking for staff (suggestions only). The total is recalculated by the LMS; nothing is saved as a mark
until the teacher saves it in the normal form (a teaching assistant's save stays provisional; faculty release).

Where it runs: the institution's own model (the existing local Qwen3, no outside provider) by default. A teacher's personal
provider is used only if the course turned on "AI grading on an outside provider" (off by default), because a submission is
restricted data. The submission is sent without the student's name, ID or e-mail."""
import hashlib
import re

from .. import ai
from . import prompts, schemas

# Rubric calibration (Master Prompt 05 §19.6): a model may give criterion-level suggestions only after it passed the synthetic
# benchmark in tools/ai_calibrate.py (8 reference responses, run twice). Results: docs/ai-assistant/04-test-results.md.
# A model that is not listed here, or listed as unsuitable, is refused with this explanation.
CALIBRATION = {
    'qwen2.5-1.5b-instruct': {'suitable': False, 'note': 'Failed calibration on 18 Dec 2026: near-full marks for average, ambiguous and '
                                                         'irrelevant answers (mean deviation far above 2 points per criterion).'},
}
PASS_RULE = 'mean absolute deviation at most 1.5 points per criterion, irrelevant answer at most 20% of the marks, repeatable within 1 point'


def calibrated(model):
    name = str(model or '').split(' (')[0].strip()
    c = CALIBRATION.get(name)
    if c is None:
        return False, f'The model {name or "(unknown)"} has not been calibrated for rubric marking yet ({PASS_RULE}).'
    return c['suitable'], c['note']


def available(db, user, course_id):
    """2.12.12: (on, why). Grading suggestions are offered only when the model that would run has passed calibration: the
    teacher's own provider where the course allows outside-provider grading, else the institution's model with AI assessment
    on for the portal and this course. The button is hidden and the endpoint refuses otherwise (the demo course and course 1
    included, since no model has passed yet)."""
    from .. import ctx, policy
    from . import gateway
    with ctx.using(course_id):
        if gateway.course_policy(db, course_id, 'rubric') and gateway.ready(db, user, 'rubric')[0]:
            return calibrated(gateway.connection(db, user).model)
        if not policy.ai_on('assess'):
            return False, 'AI grading suggestions are off for this course.'
        return calibrated(ai.marker_alias())


ROW = re.compile(r'^\|\s*([^|]+?)\s*\|\s*(\d+(?:\.\d+)?)\s*\|\s*([^|]*?)\s*\|?\s*$')


def criteria(task):
    if getattr(task, 'rubric_data', None):                  # 2.12.4 (Q-2): the structured rubric is the one source
        return [{'id': f'C{i + 1}', 'name': c['name'][:120], 'max': float(max(lv['points'] for lv in c['levels'])),
                 'descriptor': '; '.join(f"{lv['label']} ({lv['points']:g}): {lv['desc']}" for lv in c['levels'])[:300]}
                for i, c in enumerate(task.rubric_data.get('criteria', [])) if c.get('levels')]
    out = []
    for line in (task.rubric or '').splitlines():
        m = ROW.match(line.strip())
        if m and not set(m.group(1)) <= set('-: '):
            out.append({'id': f'C{len(out) + 1}', 'name': m.group(1)[:120], 'max': float(m.group(2)), 'descriptor': m.group(3)[:300]})
    return out


def rubric_version(task):
    if getattr(task, 'rubric_data', None):
        from ..rubrics import version
        return version(task.rubric_data)
    return hashlib.sha256((task.rubric or '').encode()).hexdigest()[:12]


def total(task, crit_out, crit):
    """Deterministic: the sum of accepted criterion marks, scaled to the assignment's maximum if the rubric adds up differently."""
    mx = {c['id']: float(c['max']) for c in crit}
    best = {}
    for c in crit_out:                                       # one mark per criterion, never above its maximum
        if c.get('id', '') in mx and c['id'] not in best:
            best[c['id']] = min(max(float(c['mark']), 0.0), mx[c['id']])
    got = sum(best.values()) if any('id' in c for c in crit_out) else sum(c['mark'] for c in crit_out)
    full = sum(mx.values()) or 1
    scaled = round(got / full * float(task.max_points) * 2) / 2
    return got, full, scaled


def suggest(db, user, sub, role='FACULTY'):
    """Returns {ok, criteria, total, scaled, model, where, problems, reason, text}."""
    from . import gateway
    task = sub.task
    crit = criteria(task)
    if not crit:
        return {'ok': False, 'reason': 'no_rubric', 'text': 'This assignment has no criterion rubric (rows of "| criterion | points | descriptor |"), so there is nothing to suggest against.'}
    context = {'assignment': task.title, 'brief': (task.description or '')[:2500], 'maxPoints': task.max_points,
               'criteria': crit, 'submission': (sub.text or '')[:6000] or '(no text; files only)'}
    if gateway.course_policy(db, task.course_id, 'rubric') and gateway.ready(db, user, 'rubric')[0]:
        ok, why = calibrated(gateway.connection(db, user).model)
        if not ok:
            return {'ok': False, 'reason': 'not_calibrated', 'text': 'Grading suggestions are switched off for your AI model: ' + why}
        r = gateway.run(db, user, 'rubric', task.course_id, role, context, criteria=crit, restricted=True, use_cache=False)
        if not r['ok']:
            return r
        data, model, where = r['data'], r['model'], 'your AI provider (allowed for this course)'
        problems = data.pop('_problems', [])
    else:
        ok, why = calibrated(ai.marker_alias())
        if not ok:
            return {'ok': False, 'reason': 'not_calibrated', 'text': 'Grading suggestions are switched off for the institution\'s model: ' + why}
        system, prompt = prompts.compose('rubric', role, context, schemas.RUBRIC)
        try:
            text, model = ai.chat(system, prompt, max_tokens=900, schema=schemas.RUBRIC)
        except ai.AIUnavailable as e:
            return {'ok': False, 'reason': 'unavailable', 'text': f'The institution\'s model is not available: {e}.'}
        try:
            raw = ai.parse_json(text)
        except Exception:
            raw = None
        data, problems = schemas.validate('rubric', raw, context, criteria=crit)
        if data is None:
            return {'ok': False, 'reason': 'invalid_output', 'text': 'The suggestion did not pass the LMS checks.', 'problems': problems}
        where = 'the institution\'s own model (nothing left the server)'
    got, full, scaled = total(task, data['criteria'], crit)
    names = {c['id']: c for c in crit}
    for c in data['criteria']:
        c['name'] = names[c['id']]['name']
    return {'ok': True, 'criteria': data['criteria'], 'missing': [names[m]['name'] for m in data['missing']], 'overall': data['overall'],
            'uncertainties': data['uncertainties'], 'got': got, 'full': full, 'scaled': scaled, 'max_points': task.max_points,
            'model': model, 'where': where, 'problems': problems, 'rubric_version': rubric_version(task)}
