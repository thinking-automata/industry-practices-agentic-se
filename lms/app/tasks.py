"""Jobs the worker runs (one at a time): email, announcements, the daily digest and every AI request.
Each job opens its own database session and records what it did."""
import logging
import os
from datetime import timedelta

from sqlalchemy import select

from . import ai, config, digest, logic, mailer, policy, quizfmt, settings
from .db import SessionLocal
from .models import AIJob, Announcement, Answer, Attempt, Submission, User, now
from .security import audit
from .web import fmt_dt, tz
from .ctx import course_id as cid

log = logging.getLogger('lms.tasks')
TEXT_EXT = ('txt', 'md', 'py', 'js', 'ts', 'java')


# ---------------- email ----------------

def send_email(to, subject, template, ctx):
    return mailer.send(to, subject, template, **ctx)


def send_team_invite(inv_id):
    """2.3: the email copy of a team invitation, inside the invitation's course."""
    from . import ctx, invitations
    from .models import TeamInvite
    with ctx.using(_in_course_of(TeamInvite, inv_id)):
        db = SessionLocal()
        try:
            return invitations.send(db, inv_id)
        finally:
            db.close()


def _in_course_of(model, oid):
    """The course id of a row, for jobs that must run inside that course."""
    db = SessionLocal()
    try:
        obj = db.get(model, oid)
        if obj is None:
            return None
        return obj.course_id
    finally:
        db.close()


def _demo_course(db, course_id):
    from .models import Course
    c = db.get(Course, course_id) if course_id else None
    return bool(c and c.demo_env_id)


def announce(announcement_id):
    from . import ctx
    with ctx.using(_in_course_of(Announcement, announcement_id)):
        return _announce(announcement_id)


def _announce(announcement_id):
    db = SessionLocal()
    try:
        a = db.get(Announcement, announcement_id)
        if not a or a.emailed_at or not (config.email_configured() or _demo_course(db, a.course_id)):
            return 0
        q = select(User).where(User.with_role('student'), User.active.is_(True), User.email.is_not(None))
        if a.target == 'team':
            q = q.where(User.team == a.target_team)
        n = 0
        from . import prefs
        from .models import Notification
        for u in db.scalars(q):
            m = prefs.mode(u, 'announcements')                   # 2.11.4: Instant now; Daily via the 07:00 digest; Off: the LMS only
            if m != 'instant':
                if m == 'daily':
                    db.add(Notification(course_id=a.course_id, user_id=u.id, kind='announcement', key=f'ann:{a.id}', text=a.title[:300],
                                        link='/student', channel='inapp'))
                continue
            try:
                if mailer.send(u.email, f'Course announcement: {a.title}', 'announcement', tag=f'ann:{a.id}', title=a.title, body=a.body,
                               author=a.author.full_name if a.author else 'Your teacher', when=fmt_dt(a.created_at)) in ('sent', 'captured'):
                    n += 1
            except Exception:
                log.exception('announcement mail to %s failed', u.email)
        a.emailed_at = now()
        db.commit()
        return n
    finally:
        db.close()


def send_digest(force=False, to=None, course_id=None):
    from . import ctx
    from .models import Course
    if course_id is None:
        db = SessionLocal()
        try:
            c = db.query(Course).order_by(Course.id).first()
            course_id = c.id if c else None
        finally:
            db.close()
    with ctx.using(course_id):
        return _send_digest(force, to)


def _send_digest(force=False, to=None):
    """Build and send the daily digest. to: send only to this address (the admin's test); otherwise the configured recipients."""
    db = SessionLocal()
    try:
        if not force and not digest.due(db):
            return 'not due'
        cfg = settings.get(db, 'digest')
        data = digest.build(db)
        recipients = [to] if to else cfg.get('recipients', [])
        sent = 0
        for r in recipients:
            u = db.scalar(select(User).where(User.email == r))
            if mailer.send(r, f'{policy.get("course")["code"]} daily digest · {data["day"]}', 'digest', name=(u.full_name.split()[-1] if u else 'colleague'), **data) == 'sent':
                sent += 1
        if not to:
            cfg['last_sent'] = now().astimezone(tz()).date().isoformat()
            settings.put(db, 'digest', cfg)
        audit(db, None, None, 'digest_sent', None, recipients=recipients, test=bool(to))
        db.commit()
        return f'sent to {sent}'
    finally:
        db.close()


# ---------------- AI ----------------

def _job(db, job_id):
    job = db.get(AIJob, job_id)
    job.status = 'running'
    db.commit()
    return job


def _finish(db, job, result=None, error=None, model=None):
    job.status = 'failed' if error else 'done'
    job.result, job.error, job.model, job.finished_at = result, error, model, now()
    db.commit()


def run_ai(job_id):
    from . import ctx
    with ctx.using(_in_course_of(AIJob, job_id)):
        return _run_ai(job_id)


def _run_ai(job_id):
    """Dispatch one AI job by its kind. Errors are stored on the job, never raised to the page."""
    db = SessionLocal()
    try:
        job = _job(db, job_id)
        try:
            result, model = KINDS[job.kind](db, job)
            _finish(db, job, result=result, model=model)
        except Exception as e:                       # 2.6.3: any error is recorded on the job; it never stays "running"
            db.rollback()
            job = db.get(AIJob, job_id)
            _finish(db, job, error=str(e)[:500])
        return job.status
    finally:
        db.close()


def _actor(db, job):
    return db.get(User, job.requested_by) if job.requested_by else None


def _draft_only(model=None):
    """True when an AI mark may only be a draft for a teacher to confirm: the admin's setting, or (2.12.14, S7) a model that has
    not passed the rubric calibration. A "final" AI mark is written only by a calibrated model."""
    from . import policy
    from .assist import grading
    return bool(policy.get('ai').get('draft_only')) or not grading.calibrated(model)[0]


def _assess_answer(db, job):
    ans = db.get(Answer, job.params['answer_id'])
    att = ans.attempt
    q = next(x for x in att.snapshot['questions'] if x['id'] == ans.question_id)
    res = ai.assess(q['question'], q.get('rubric'), q.get('sample_answer'), str(ans.response or ''), ans.max_points)
    ans.ai_points, ans.ai_feedback, ans.ai_model, ans.ai_at = res['score'], res['feedback'], res['model'], now()
    final = att.quiz.ai_mode == 'final' and not _draft_only(res['model'])
    if final:
        ans.manual_points = res['score']
        ans.feedback = ans.feedback or res['feedback']
        logic.recompute(att)
    audit(db, None, _actor(db, job), 'ai_assess_answer', f'answer:{ans.id}', quiz=att.quiz.key, student=att.user.username,
          score=res['score'], model=res['model'], mode='final' if final else 'draft')
    return res, res['model']


def submission_text(sub, limit=8000):
    parts = [sub.text or '']
    for f in sub.files:
        ext = f.original_name.rsplit('.', 1)[-1].lower()
        if ext in TEXT_EXT:
            try:
                with open(logic.file_path(f), encoding='utf-8', errors='replace') as fh:
                    parts.append(f'--- file {f.original_name} ---\n' + fh.read(limit))
            except OSError:
                pass
        else:
            parts.append(f'--- file {f.original_name} (not read by the AI) ---')
    return '\n'.join(parts)[:limit]


def _assess_submission(db, job):
    sub = db.get(Submission, job.params['submission_id'])
    t = sub.task
    res = ai.assess(f'{t.title}\n{t.description}', t.rubric, None, submission_text(sub), t.max_points)
    sub.ai_score, sub.ai_feedback, sub.ai_model, sub.ai_at = res['score'], res['feedback'], res['model'], now()
    final = t.ai_mode == 'final' and not _draft_only(res['model'])
    if final:
        sub.grade = res['score']
        sub.feedback = sub.feedback or res['feedback']
        sub.graded_at, sub.graded_by = now(), None
    audit(db, None, _actor(db, job), 'ai_assess_submission', f'submission:{sub.id}', task=t.id, student=sub.user.username,
          score=res['score'], model=res['model'], mode='final' if final else 'draft')
    return res, res['model']


def _draft_feedback(db, job):
    sub = db.get(Submission, job.params['submission_id'])
    text, model = ai.draft_feedback(f'{sub.task.title}\n{sub.task.description}', submission_text(sub), sub.grade, sub.task.max_points)
    return {'feedback': text}, model


def _explain(db, job):
    att = db.get(Attempt, job.params['attempt_id'])
    q = next(x for x in att.snapshot['questions'] if x['id'] == job.params['question_id'])
    ans = next(a for a in att.answers if a.question_id == q['id'])
    text, model = ai.explain_mistake(q['question'], quizfmt.response_text(q, ans.response), quizfmt.answer_text(q), q.get('explanation'))
    return {'text': text, 'question_id': q['id']}, model


def _grounding(q, material):
    """2.6.1: a warning (never a silent fix) when the keyed answer cannot be found in the material, so the teacher checks it."""
    import re as _re
    try:
        key = quizfmt.answer_text(q)
    except Exception:
        return []
    # generic subject words prove nothing ("Factory Pattern" is not supported by the word "pattern" alone): live audit, 2.6.2
    generic = {'true', 'false', 'none', 'that', 'this', 'with', 'from', 'pattern', 'patterns', 'design', 'software', 'system', 'systems',
               'principle', 'principles', 'code', 'data', 'model', 'models', 'process', 'method', 'approach', 'example', 'using', 'which',
               'only', 'used', 'uses', 'use', 'across', 'each', 'other', 'more', 'most', 'less', 'make', 'makes', 'made', 'have', 'into',
               'than', 'they', 'them', 'their', 'there', 'when', 'what', 'where', 'will', 'would', 'should', 'could', 'about', 'also',
               'between', 'within', 'without', 'some', 'many', 'very', 'such', 'both', 'like', 'over', 'under', 'part', 'parts', 'type', 'types'}
    words = [w for w in _re.findall(r'[a-z]{4,}', str(key).lower()) if w not in generic]
    if q.get('type') == 'true_false' or not words:
        return []
    vocab = set(_re.findall(r'[a-z]{3,}', str(material).lower()))              # whole words only ("port" is not in "report")
    found = sum(1 for w in words if w in vocab or w.rstrip('s') in vocab or (w + 's') in vocab)
    return [] if found >= max(1, (len(words) + 1) // 2) else ['check this answer against the material: its key words are not in the source']


def _questions(db, job):
    """Question drafts from published course material (not restricted data). 2.6.3: the teacher's own free AI first, through the
    orchestrator (strict $0); the institution's model on the server as the fallback."""
    p = job.params
    data = model = None
    actor = _actor(db, job)
    if actor is not None and p.get('personal') and not p.get('pasted'):
        from .assist import gateway as G
        if G.ready(db, actor, 'drafts')[0] and G.course_policy(db, job.course_id, 'drafts'):
            ctx_ = {'week': p['week'], 'n': p['n'], 'types': p['types'], 'material': (p.get('material') or '')[:6000]}
            r = G.run(db, actor, 'drafts', job.course_id, 'FACULTY', ctx_, use_cache=False)
            if r.get('ok'):
                data, model = {'questions': r['data']['questions']}, f'{r["model"]} (your own AI, {r["cost_status"]})'
    if data is None:                     # the institution's model (raises AIUnavailable, recorded on the job, if it is not set up)
        data, model = ai.question_drafts(p['material'], p['week'], p['n'], p['types'])
    qs = data.get('questions') if isinstance(data, dict) else None
    if not isinstance(qs, list):
        raise ValueError('the model did not return a list of questions')
    checked, seen = [], set()
    material = (p.get('material') or '').lower()
    for i, q in enumerate(qs[:20], 1):
        if isinstance(q, dict):
            q['id'] = f'p{i:02d}'
            errors, _ = quizfmt.validate_question(q)
            norm = ' '.join(str(q.get('question') or '').lower().split())
            if norm and norm in seen:
                errors = list(errors) + ['the same question appears twice']        # 2.6.1: no duplicates in a draft
            seen.add(norm)
            if q.get('type') and q.get('type') not in (p.get('types') or [q.get('type')]):
                errors = list(errors) + [f'type {q.get("type")} was not asked for']
            checked.append({'question': q, 'errors': errors, 'check': [] if errors else _grounding(q, material)})
    for c in checked:                                                # 2.6.3: every key is the teacher's to confirm
        if not c['errors']:
            c['check'] = c['check'] + ['check the answer key before unlocking']
    draft = {'format': 2, 'kind': 'practice', 'week': p['week'], 'set': 2, 'title': 'Practice set (AI draft, review before use)',
             'questions': [c['question'] for c in checked if not c['errors']]}
    return {'checked': checked, 'draft': draft}, model


def _similarity(db, job):
    subs = [s for s in db.scalars(select(Submission).where(Submission.task_id == job.params['task_id']))
            if not s.user.is_preview]
    need = [s for s in subs if not s.embedding or s.embedding_model != config.EMBED_MODEL]
    model = config.EMBED_MODEL
    for s in need:
        text = submission_text(s, 6000).strip()
        if not text:
            continue
        vec, model = ai.embed(['clustering: ' + text])  # nomic-embed task prefix
        s.embedding, s.embedding_model = vec[0], model
    db.flush()
    pairs = []
    have = [s for s in subs if s.embedding]
    for i in range(len(have)):
        for j in range(i + 1, len(have)):
            sim = ai.cosine(have[i].embedding, have[j].embedding)
            if sim >= config.SIMILARITY_FLAG - 0.1:
                pairs.append({'a': have[i].user.full_name, 'b': have[j].user.full_name, 'a_id': have[i].id, 'b_id': have[j].id,
                              'similarity': round(sim, 3), 'flag': sim >= config.SIMILARITY_FLAG})
    pairs.sort(key=lambda p: -p['similarity'])
    return {'pairs': pairs[:50], 'checked': len(have), 'threshold': config.SIMILARITY_FLAG}, model


def _at_risk_explain(db, job):
    s = db.get(User, job.params['user_id'])
    risk = next((r for r in logic.at_risk(db, [s]) if r['user'].id == s.id), None)
    prog = logic.progress(db, [s])[s.id]
    weeks = '; '.join(f'W{w}: quiz {c["graded"] if c["graded"] is not None else "-"}%, practice {c["practice_n"]}, tasks {c["submitted"]}/{c["tasks"]}'
                      for w, c in prog.items() if c['tasks'] or c['graded'] is not None or c['practice_n'])
    facts = f'Student: {s.full_name}\nFlags: {", ".join(risk["reasons"]) if risk else "none"}\nWeeks: {weeks or "no activity"}\n' \
            f'Last login: {fmt_dt(s.last_login_at) or "never"}'
    text, model = ai.summarise('You help a teacher understand why a student may be struggling. In 3-4 sentences, using only the facts, '
                               'explain the pattern and suggest one supportive action. Do not diagnose or speculate about personal life.', facts)
    return {'text': text}, model


def _digest_summary(db, job):
    data = digest.build(db, use_ai=True)
    return {'summary': data['summary'], 'source': data['summary_source']}, None


def _reflection_feedback(db, job):
    """2.6.1: a feedback draft for one reflection or team document, on the institution's own model (restricted data stays on
    the server). The result is a draft only: nothing is saved as feedback or released until a teacher does so."""
    from .models import FormResponse, FormTemplate
    r = db.get(FormResponse, job.params['response_id'])
    t = db.get(FormTemplate, r.template_id)
    parts = []
    for q in (t.questions or []):
        a = (r.answers or {}).get(q.get('id'))
        if a and q.get('type') != 'signatures':
            text = a if isinstance(a, str) else ('; '.join(str(x) for x in a) if isinstance(a, list) else
                                                  '; '.join(f'{k}: {v}' for k, v in a.items()) if isinstance(a, dict) else str(a))
            parts.append(f'{q.get("label")}:\n{text}')
    if not parts:
        raise ValueError('This response has no written answers to give feedback on.')
    text, model = ai.reflection_feedback(f'{t.title}\n\n' + '\n\n'.join(parts))
    return {'feedback': text.strip()}, model


def _rubric_suggest(db, job):
    """2.5: criterion-level grading suggestion (assist.grading). A suggestion only: nothing is written to the submission."""
    from .assist import grading
    sub = db.get(Submission, job.params['submission_id'])
    r = grading.suggest(db, _actor(db, job), sub, job.params.get('role') or 'FACULTY')
    if not r.get('ok'):
        raise ValueError(r.get('text') or 'no suggestion')
    return r, r.get('model')


def _course_setup(db, job):
    """2.20.0: the AI course-setup draft (the teacher's own free AI, a long budget): the draft goes to the import review page."""
    from sqlalchemy.orm.attributes import flag_modified
    from . import aisetup, settings as S
    from .assist import gateway as G
    from .copo import STANDARD_POS
    from .models import Course
    from .routes.courseplan import parse
    user, c = _actor(db, job), db.get(Course, job.course_id)
    p = job.params or {}
    r = G.run(db, user, 'setup', c.id, 'FACULTY', {'course': {'code': c.code, 'title': c.title}, 'pos': [f'{k} {v}' for k, v in STANDARD_POS],
                                                   'syllabus': p.get('text') or ''}, use_cache=False)
    if not r.get('ok'):
        raise RuntimeError(r.get('text') or 'The AI could not write a draft this time.')
    ch, problems = parse(aisetup.to_workbook(r['data'], c), c.code, [k for k, _ in S.categories(db)], int(S.get(db, 'calendar').get('weeks') or 14))
    c.settings = dict(c.settings or {}, import_pending={'by': user.id, 'changes': ch, 'problems': problems,
                                                       'file': f'AI draft from {(p.get("file") or "the syllabus")[:80]} ({r.get("model") or "free model"})'})
    flag_modified(c, 'settings')
    return {'weeks': len((ch.get('weeks') or {})), 'problems': len(problems)}, r.get('model')


KINDS = {'course_setup': _course_setup, 'reflection_feedback': _reflection_feedback, 'rubric_suggest': _rubric_suggest, 'assess_answer': _assess_answer, 'assess_submission': _assess_submission, 'draft_feedback': _draft_feedback,
         'explain': _explain, 'questions': _questions, 'similarity': _similarity, 'at_risk': _at_risk_explain,
         'digest': _digest_summary}


def start_ai(db, kind, target, user, **params):
    """Create the job row and queue it. Returns the job. Refused when the admin turned the feature off."""
    from fastapi import HTTPException
    from . import policy
    if not policy.ai_on(policy.KIND_FEATURE.get(kind)):
        raise HTTPException(403, 'This AI feature is turned off on this portal (Admin → AI).')
    job = AIJob(kind=kind, course_id=cid(), target=target, requested_by=user.id if user else None, params=params)
    db.add(job)
    db.commit()
    from .jobs import enqueue
    enqueue('app.tasks.run_ai', job.id)
    db.refresh(job)
    return job


INTERRUPTED = 'Interrupted: the worker restarted while this was running. Use "Run again" to start it once more.'


def mark_interrupted():
    """2.6.4: called when the worker starts. There is one worker and it runs one job at a time, and jobs run in the web process
    only when there is no Redis (and then no worker), so a job still 'running' at this moment was cut off by a restart.
    Queued jobs are left alone: their queue entries survive in Redis (append-only file) and run next."""
    db = SessionLocal()
    try:
        jobs = list(db.scalars(select(AIJob).where(AIJob.status == 'running')))
        for j in jobs:
            j.status, j.error, j.finished_at = 'failed', INTERRUPTED, now()
        db.commit()
        return [j.id for j in jobs]
    finally:
        db.close()


def run_again(db, job, user):
    """A new job with the same kind, target and settings as a failed one (the failed row stays as the record)."""
    if job.kind not in KINDS or job.status != 'failed':
        raise ValueError('only a failed AI request can be run again')
    if job.kind == 'questions' and (job.params or {}).get('personal'):
        new = AIJob(kind=job.kind, course_id=job.course_id, target=job.target, requested_by=user.id, params=dict(job.params))
        db.add(new)
        db.commit()
        from .jobs import enqueue
        enqueue('app.tasks.run_ai', new.id)
        db.refresh(new)
        return new
    return start_ai(db, job.kind, job.target, user, **(job.params or {}))


def latest_job(db, kind, target):
    return db.scalar(select(AIJob).where(AIJob.course_id == cid(), AIJob.kind == kind, AIJob.target == target).order_by(AIJob.id.desc()).limit(1))


def clean_old_jobs():
    db = SessionLocal()
    try:
        db.query(AIJob).filter(AIJob.created_at < now() - timedelta(days=120)).delete()
        db.commit()
    finally:
        db.close()


def week_material(week):
    """Text of a week's public pages, for AI question drafts."""
    base = os.path.join(config.CONTENT_DIR, 'weeks', f'week-{week:02d}')
    out = []
    for name in ('README.md', 'details.md', 'homework.md', 'stream-a/README.md', 'stream-a/exercise.md', 'stream-b/README.md', 'stream-b/experiments.md'):
        try:
            with open(os.path.join(base, name), encoding='utf-8') as fh:
                out.append(fh.read())
        except OSError:
            pass
    return '\n\n'.join(out)


# ---------------- results release email ----------------

def release_payload(db, quiz, attempt):
    """What a student may receive about one released attempt (respects score-only vs full release)."""
    from . import logic as _l
    full = _l.answers_visible(quiz)
    qs = {q['id']: q for q in attempt.snapshot['questions']}
    items = []
    if full:
        for i, a in enumerate(attempt.answers, 1):
            if a.status == 'correct' or a.question_id not in qs:
                continue
            q = qs[a.question_id]
            items.append({'n': i, 'question': q['question'], 'yours': quizfmt.response_text(q, a.response),
                          'right': quizfmt.answer_text(q) if quizfmt.qtype(q) != 'open' else '', 'marks': f'{a.points:g} / {a.max_points:g}',
                          'feedback': a.feedback or ''})
    return {'title': quiz.title, 'score': f'{attempt.score:g} / {attempt.max_score:g}', 'percent': attempt.percent, 'full': full,
            'items': items, 'summary': attempt.feedback or '', 'link': f'{config.SITE_URL}/student/attempt/{attempt.id}'}


def notify_release(quiz_id):
    from . import ctx
    from .models import Quiz
    with ctx.using(_in_course_of(Quiz, quiz_id)):
        return _notify_release(quiz_id)


def _notify_release(quiz_id):
    """Email each student their released result: one email per student (their latest counted attempt)."""
    from .models import Quiz
    from . import logic as _l
    db = SessionLocal()
    try:
        quiz = db.get(Quiz, quiz_id)
        if not quiz or quiz.release_notified_at or not _l.results_visible(quiz) or not config.email_configured():
            return 0
        by = {}
        for a in db.scalars(select(Attempt).where(Attempt.quiz_id == quiz.id, Attempt.status == 'submitted').order_by(Attempt.number)):
            by.setdefault(a.user_id, []).append(a)
        latest = {uid: _l.best_for_grade(v)[0] for uid, v in by.items()}     # the attempt that counts, as in the grade book
        sent = 0
        for uid, a in latest.items():
            u = db.get(User, uid)
            if not u or not u.active or not u.email:
                continue
            try:
                if mailer.send(u.email, f'Your result: {quiz.title}', 'results', name=u.full_name, **release_payload(db, quiz, a)) == 'sent':
                    sent += 1
            except Exception:
                log.exception('result mail to %s failed', u.email)
        quiz.release_notified_at = now()
        audit(db, None, None, 'results_emailed', f'quiz:{quiz.key}', sent=sent, students=len(latest))
        db.commit()
        return sent
    finally:
        db.close()


def due_release_notices():
    """Scheduled releases whose time has come and that asked for an email."""
    from .models import Quiz
    db = SessionLocal()
    try:
        return [q.id for q in db.scalars(select(Quiz).where(Quiz.notify_on_release.is_(True), Quiz.release_notified_at.is_(None),
                                                             Quiz.release_at.is_not(None), Quiz.release_at <= now()))]
    finally:
        db.close()
