"""The daily digest for the course coordinator (Shamim): last 24 hours, grading queue, students at risk,
quiz statistics and a short AI summary (or a plain summary when the model is not available)."""
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import ai, logic, settings
from .models import Attempt, AuditLog, Quiz, Submission, Task, User, now
from .web import fmt_dt, tz
from .ctx import course_id as cid


def semester_week(db, day=None):
    sem = settings.get(db, 'semester')
    if not sem.get('start'):
        return None
    day = day or now().astimezone(tz()).date()
    start = date.fromisoformat(sem['start'])
    return (day - start).days // 7 + 1 if day >= start else None


def in_semester(db, day=None):
    sem = settings.get(db, 'semester')
    if not sem.get('start') or not sem.get('end'):
        return False
    day = day or now().astimezone(tz()).date()
    return date.fromisoformat(sem['start']) <= day <= date.fromisoformat(sem['end'])


def build(db: Session, use_ai=True):
    t = now()
    since = t - timedelta(hours=24)
    students = list(db.scalars(select(User).where(User.class_member(), User.active.is_(True))))
    ids = [s.id for s in students] or [-1]
    logins = db.scalar(select(func.count(func.distinct(AuditLog.actor_id))).where(AuditLog.action == 'login', AuditLog.at > since, AuditLog.actor_id.in_(ids)))
    in_q = Attempt.quiz_id.in_(select(Quiz.id).where(Quiz.course_id == cid()))          # this course only
    in_t = Submission.task_id.in_(select(Task.id).where(Task.course_id == cid()))
    attempts = list(db.scalars(select(Attempt).where(in_q, Attempt.submitted_at > since, Attempt.user_id.in_(ids), Attempt.status == 'submitted')))
    subs_new = db.scalar(select(func.count()).select_from(Submission).where(in_t, Submission.submitted_at > since, Submission.user_id.in_(ids)))
    pend_a = list(db.scalars(select(Attempt).where(in_q, Attempt.needs_grading.is_(True), Attempt.status == 'submitted', Attempt.user_id.in_(ids)).order_by(Attempt.submitted_at)))
    pend_s = list(db.scalars(select(Submission).where(in_t, Submission.graded_at.is_(None), logic.awaiting_marking(), Submission.user_id.in_(ids)).order_by(Submission.submitted_at)))
    pending = [{'what': f'Quiz: {a.quiz.title}', 'who': a.user.full_name, 'when': fmt_dt(a.submitted_at)} for a in pend_a] + \
              [{'what': f'Assignment: {s.task.title}', 'who': s.user.full_name, 'when': fmt_dt(s.submitted_at)} for s in pend_s]
    risk = logic.at_risk(db, students, t)
    quizzes = []
    for q in db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.kind == 'graded', Quiz.present.is_(True)).order_by(Quiz.week)):
        st = logic.quiz_stats(db, q)
        quizzes.append({'title': q.title, 'state': logic.STATE_TEXT[logic.quiz_state(q)], 'n': st['students'],
                        'median': f'{st["median"]}%' if st['median'] is not None else '–'})
    headline = [('Active students', logins or 0), ('Quiz attempts', sum(1 for a in attempts if a.quiz.kind == 'graded')),
                ('Practice attempts', sum(1 for a in attempts if a.quiz.kind == 'practice')), ('New submissions', subs_new or 0),
                ('To grade', len(pending)), ('At risk', len(risk))]
    risk = [dict(r, reasons=[bn_reason(x) for x in r['reasons']]) for r in risk]      # 2.8.1: the digest e-mail is bilingual
    facts = '\n'.join(f'{k}: {v}' for k, v in headline) + '\nAt risk: ' + '; '.join(f'{r["name"]}: {", ".join(r["reasons"])}' for r in risk[:10]) \
        + '\nQuizzes: ' + '; '.join(f'{q["title"]} {q["state"]}, {q["n"]} submitted, median {q["median"]}' for q in quizzes)
    summary, source = plain_summary(headline, risk), 'LMS-এর লেখা'
    from . import policy
    if use_ai and policy.ai_on('digest'):
        try:
            summary, model = ai.summarise('You write a 3-4 sentence morning summary for a course coordinator. Use only the facts given. '
                                          'Lead with what needs action today. Write in Bangla, keeping names, numbers, course titles and '
                                          'key terms (Student, Quiz, Assignment, Submission, Grading, Team) in English. No lists, no greetings.', facts)
            source = f'AI draft ({model}); নিচের Table মিলিয়ে নিন'
        except Exception:
            pass
    return {'day': t.astimezone(tz()).strftime('%A %d %B %Y'), 'week': semester_week(db), 'headline': headline, 'pending': pending[:30],
            'at_risk': risk[:30], 'quizzes': quizzes, 'summary': summary, 'summary_source': source}


def plain_summary(headline, risk):
    """2.8.1: Bangla with English key terms and numbers, like the rest of the digest e-mail."""
    h = dict(headline)
    parts = [f'গত 24 hours-এ {h["Active students"]} জন Student active ছিলেন: {h["Quiz attempts"]}টি Quiz attempt, '
             f'{h["Practice attempts"]}টি Practice attempt এবং {h["New submissions"]}টি নতুন Submission।']
    parts.append(f'{h["To grade"]}টি item Grading-এর অপেক্ষায়।' if h['To grade'] else 'Grading-এর জন্য কিছু অপেক্ষায় নেই।')
    if risk:
        parts.append(f'{len(risk)} জন Student-এর সাহায্য লাগতে পারে, প্রথমে {risk[0]["name"]}।')
    return ' '.join(parts)


def bn_reason(text):
    """The at-risk reasons of logic.at_risk, in Bangla with English key terms (the LMS pages keep the English)."""
    import re
    if text.startswith('low graded quiz: '):
        return 'Graded Quiz-এ কম Score: ' + text[len('low graded quiz: '):]
    m = re.fullmatch(r'(\d+) assignments missing after the deadline', text)
    if m:
        return f'Deadline-এর পরেও {m.group(1)}টি Assignment জমা হয়নি'
    return {'no login for 7 days': '7 days ধরে Login নেই', 'has never logged in': 'এখনো কখনো Login করেননি'}.get(text, text)


def due(db: Session, t: datetime = None):
    """True when today's digest should go out now: in the semester, after the send time, not yet sent today."""
    cfg = settings.get(db, 'digest')
    if not cfg.get('enabled') or not cfg.get('recipients'):
        return False
    local = (t or now()).astimezone(tz())
    if not in_semester(db, local.date()):
        return False
    hh, mm = (int(x) for x in (cfg.get('time') or '08:00').split(':'))
    return (local.hour, local.minute) >= (hh, mm) and cfg.get('last_sent') != local.date().isoformat()
