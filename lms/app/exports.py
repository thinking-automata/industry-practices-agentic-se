"""Downloads for teachers: scripts (HTML and PDF), CSV results, ZIP bundles, grade book."""
import csv
import io
import os
import re
import zipfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import logic, quizfmt
from .i18n import team_label
from .models import Attempt, Quiz, Submission, Task, User, now
from .web import fmt_dt, templates
from .ctx import course_id as cid

FONT_DIRS = ('/usr/share/fonts/truetype/dejavu', os.path.join(os.path.dirname(__file__), 'static', 'fonts'))


def cell(v):
    """Stop spreadsheet formula injection from text students typed."""
    if isinstance(v, str) and v[:1] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + v
    return v


def safe_workbook(wb):
    """2.12.14 (S10): no cell of a generated workbook is a formula. openpyxl turns any text starting with "=" into a formula;
    stored as text it shows as typed and never runs. (Text cells starting with + - @ are not evaluated in .xlsx files.)"""
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if c.data_type == 'f':
                    c.data_type = 's'
    return wb


class SafeWriter:
    def __init__(self, buf):
        self.w = csv.writer(buf)

    def writerow(self, row):
        self.w.writerow([cell(v) for v in row])

    def writerows(self, rows):
        for r in rows:
            self.writerow(r)


def slug(text):
    return re.sub(r'[^A-Za-z0-9]+', '-', str(text or '')).strip('-')[:60] or 'x'


def student_label(u: User):
    return f'{slug(u.student_id or u.username)}-{slug(u.full_name)}'      # 2.12.14 (S17): no "../" or "/" from an ID in a ZIP path


def script_items(attempt: Attempt):
    """One row per question: the question, the student's answer, the key, the marks."""
    qs = {q['id']: q for q in attempt.snapshot['questions']}
    rows = []
    for ans in attempt.answers:
        q = qs.get(ans.question_id)
        if not q:
            continue
        rows.append({'q': q, 'ans': ans, 'type': quizfmt.qtype(q), 'response': quizfmt.response_text(q, ans.response),
                     'key': quizfmt.answer_text(q), 'explanation': q.get('explanation', ''), 'rubric': q.get('rubric', '')})
    return rows


def record_html(db: Session, student: User, attempts=None, submissions=None, standalone=True):
    """A printable HTML record of one student: every quiz script and every task submission."""
    if attempts is None:
        attempts = list(db.scalars(select(Attempt).join(Quiz, Quiz.id == Attempt.quiz_id).where(Attempt.user_id == student.id, Quiz.course_id == cid())
                                   .order_by(Attempt.quiz_id, Attempt.number)))
    if submissions is None:
        submissions = list(db.scalars(select(Submission).join(Task, Task.id == Submission.task_id).where(Submission.user_id == student.id, Task.course_id == cid())
                                      .order_by(Submission.task_id)))
    tpl = templates.get_template('export/record.html')
    from . import attendance as _att                       # 2.12.5 (Q-7)
    return tpl.render(student=student, attempts=[(a, script_items(a)) for a in attempts], submissions=submissions,
                      dt=fmt_dt, effective_grade=logic.effective_grade, css=_css(), course=_course(),
                      attendance=_att.summary(db, cid(), [student.id]).get(student.id))


def _course():
    from . import policy
    return policy.get('course')


def _css():
    return open(os.path.join(os.path.dirname(__file__), 'static', 'style.css'), encoding='utf-8').read()


def record_pdf(db: Session, student: User, attempts=None, submissions=None):
    from fpdf import FPDF
    if attempts is None:
        attempts = list(db.scalars(select(Attempt).join(Quiz, Quiz.id == Attempt.quiz_id).where(Attempt.user_id == student.id, Quiz.course_id == cid())
                                   .order_by(Attempt.quiz_id, Attempt.number)))
    if submissions is None:
        submissions = list(db.scalars(select(Submission).join(Task, Task.id == Submission.task_id).where(Submission.user_id == student.id, Task.course_id == cid())
                                      .order_by(Submission.task_id)))
    pdf = FPDF(format='A4')
    pdf.set_auto_page_break(True, 15)
    pdf.set_margins(18, 16, 18)
    font = 'Helvetica'
    for d in FONT_DIRS:
        if os.path.exists(os.path.join(d, 'DejaVuSans.ttf')):
            pdf.add_font('DejaVu', '', os.path.join(d, 'DejaVuSans.ttf'))
            pdf.add_font('DejaVu', 'B', os.path.join(d, 'DejaVuSans-Bold.ttf'))
            font = 'DejaVu'
            break

    def txt(s):
        s = str(s if s is not None else '')
        return s if font == 'DejaVu' else s.encode('latin-1', 'replace').decode('latin-1')

    def para(s, size=10, bold=False, color=(34, 38, 43), gap=1):
        pdf.set_font(font, 'B' if bold else '', size)
        pdf.set_text_color(*color)
        pdf.multi_cell(0, size * 0.5, txt(s), new_x='LMARGIN', new_y='NEXT', align='L')
        pdf.ln(gap)

    pdf.add_page()
    from . import policy
    para(policy.get('course')['name'], 9, color=(92, 99, 107))
    para(f'Student record: {student.full_name}', 16, True)
    from . import attendance as _att                       # 2.12.5 (Q-7)
    _a = _att.summary(db, cid(), [student.id]).get(student.id)
    para(f'Student ID {student.student_id or "-"} · username {student.username} · {team_label(student.team) if student.team else "team -"}'
         + (f' · attendance {_a["percent"]}% ({_a["present"]} present, {_a["late"]} late, {_a["absent"]} absent)' if _a else ''),
         10, color=(92, 99, 107), gap=4)
    for a in attempts:
        q = a.quiz
        para(f'{q.title} · attempt {a.number}', 13, True)
        status = 'VOIDED: ' + (a.void_reason or '') if a.status == 'voided' else (
            f'{a.score:g} / {a.max_score:g} ({a.percent}%)' + (' · open answers not marked yet' if a.needs_grading else ''))
        para(f'Started {fmt_dt(a.started_at)} · submitted {fmt_dt(a.submitted_at) or "not submitted"} · {status}', 9, color=(92, 99, 107), gap=2)
        for i, r in enumerate(script_items(a), 1):
            para(f'{i}. {r["q"]["question"]}', 10, True)
            if r['q'].get('figure'):
                para(f'[Figure: {r["q"]["figure"].get("alt", "")}]', 9, color=(92, 99, 107))
            para(f'Answer: {r["response"]}', 10)
            if r['type'] != 'open':
                para(f'Key: {r["key"]}', 9, color=(92, 99, 107))
            para(f'Marks: {r["ans"].points:g} / {r["ans"].max_points:g}' + (f' · Feedback: {r["ans"].feedback}' if r['ans'].feedback else ''),
                 9, color=(31, 58, 95), gap=2)
        if a.feedback:
            para(f'Teacher feedback: {a.feedback}', 10, color=(31, 58, 95))
        pdf.ln(3)
    for s in submissions:
        para(f'Assignment: {s.task.title}', 13, True)
        g = logic.effective_grade(s)
        para(f'Submitted {fmt_dt(s.submitted_at)}' + (' (late)' if s.is_late else '')
             + (f' · grade {g:g} / {s.task.max_points:g}' if g is not None else ' · not graded yet'), 9, color=(92, 99, 107))
        if s.text:
            para(s.text[:20000], 10)
        if s.files:
            para('Files: ' + ', '.join(f.original_name for f in s.files), 9, color=(92, 99, 107))
        if s.feedback:
            para(f'Feedback: {s.feedback}', 10, color=(31, 58, 95))
        pdf.ln(3)
    if not attempts and not submissions:
        para('No quiz attempts or submissions yet.', 10)
    return bytes(pdf.output())


def unofficial_record_pdf(student: User, groups, site=None):
    """The student's record across every term: released results only, clearly marked UNOFFICIAL on every page."""
    from fpdf import FPDF

    class PDF(FPDF):
        def header(self):
            self.set_font(font, 'B', 9)
            self.set_text_color(176, 0, 32)
            self.cell(0, 6, txt('UNOFFICIAL RECORD - not a transcript'), align='R', new_x='LMARGIN', new_y='NEXT')

        def footer(self):
            self.set_y(-12)
            self.set_font(font, '', 8)
            self.set_text_color(92, 99, 107)
            self.cell(0, 6, txt(f'Unofficial: made by {site or "the LMS"} on {fmt_dt(now())} from released results only. Page {self.page_no()}'),
                      align='C')

    font = 'Helvetica'
    pdf = PDF(format='A4')
    for d in FONT_DIRS:
        if os.path.exists(os.path.join(d, 'DejaVuSans.ttf')):
            pdf.add_font('DejaVu', '', os.path.join(d, 'DejaVuSans.ttf'))
            pdf.add_font('DejaVu', 'B', os.path.join(d, 'DejaVuSans-Bold.ttf'))
            font = 'DejaVu'
            break

    def txt(s):
        s = str(s if s is not None else '')
        return s if font == 'DejaVu' else s.encode('latin-1', 'replace').decode('latin-1')

    def para(s, size=10, bold=False, color=(34, 38, 43), gap=1):
        pdf.set_font(font, 'B' if bold else '', size)
        pdf.set_text_color(*color)
        pdf.multi_cell(0, size * 0.5, txt(s), new_x='LMARGIN', new_y='NEXT', align='L')
        pdf.ln(gap)

    pdf.set_title('Unofficial record')
    pdf.set_subject('Unofficial record: released results only, not a transcript')
    pdf.set_auto_page_break(True, 18)
    pdf.set_margins(18, 14, 18)
    pdf.add_page()
    para('Unofficial student record', 18, True)
    para(f'{student.full_name} - {student.email or student.username}', 11, color=(92, 99, 107), gap=4)
    any_course = False
    for label, terms in groups:
        for term, rows in terms:
            para(f'{term.name} ({label.lower()})', 13, True, color=(31, 58, 95), gap=2)
            for r in rows:
                any_course = True
                c = r['course']
                para(f'{c.code} - {c.title}', 11, True)
                para(f'{c.institution or ""} {("- " + c.department) if c.department else ""}'.strip() +
                     f' - student ID {r["student_id"] or "-"}', 9, color=(92, 99, 107))
                grade = f'{r["final"]}%' if r['phase'] == 'past' else (f'{r["to_date"]}% so far' if r['to_date'] is not None else 'nothing released yet')
                para(f'{"Final grade" if r["phase"] == "past" else "Grade"}: {grade}', 10)
                for q in r['quizzes']:
                    para(f'  {q["title"]}: {q["result"]}', 9)
                for t in r['tasks']:
                    para(f'  {t["title"]}: {t["result"]}', 9)
                pdf.ln(2)
    if not any_course:
        para('No courses yet.', 10)
    return bytes(pdf.output())


def quiz_csv(db: Session, quiz: Quiz):
    attempts = list(db.scalars(select(Attempt).join(User, User.id == Attempt.user_id)
                               .where(Attempt.quiz_id == quiz.id, User.is_preview.is_(False)).order_by(Attempt.user_id, Attempt.number)))
    qids = [q['id'] for q in quiz.content['questions']]
    buf = io.StringIO()
    w = SafeWriter(buf)
    w.writerow(['student_id', 'username', 'name', 'team', 'attempt', 'status', 'started', 'submitted', 'over_time',
                'score', 'max', 'percent', 'needs_grading'] + qids)
    for a in attempts:
        counts = logic.counts_for_grade(a)
        pts = {x.question_id: x.points for x in a.answers} if counts else {}
        w.writerow([a.user.student_id, a.user.username, a.user.full_name, a.user.team or '', a.number, a.status,
                    fmt_dt(a.started_at), fmt_dt(a.submitted_at), a.over_time] +
                   ([a.score, a.max_score, a.percent, a.needs_grading] if counts else ['', '', '', ''])   # a voided attempt does not count
                   + [pts.get(q, '') for q in qids])
    return buf.getvalue(), attempts


def quiz_zip(db: Session, quiz: Quiz):
    text, attempts = quiz_csv(db, quiz)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(f'{slug(quiz.key)}/results.csv', text)
        for a in attempts:
            z.writestr(f'{slug(quiz.key)}/scripts/{student_label(a.user)}-attempt{a.number}.html',
                       record_html(db, a.user, attempts=[a], submissions=[]))
    return buf.getvalue()


def task_zip(db: Session, task: Task):
    subs = list(db.scalars(select(Submission).join(User, User.id == Submission.user_id)
                           .where(Submission.task_id == task.id, User.is_preview.is_(False)).order_by(Submission.user_id)))
    root = f'task-{task.id}-{slug(task.title)}'
    buf = io.BytesIO()
    out = io.StringIO()
    w = SafeWriter(out)
    w.writerow(['student_id', 'username', 'name', 'team', 'submitted', 'late', 'files', 'grade', 'grade_after_penalty', 'max', 'feedback'])
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for s in subs:
            label = student_label(s.user)
            w.writerow([s.user.student_id, s.user.username, s.user.full_name, s.user.team or '', fmt_dt(s.submitted_at), s.is_late,
                        len(s.files), s.grade if s.grade is not None else '', logic.effective_grade(s) if s.grade is not None else '',
                        task.max_points, s.feedback or ''])
            if s.text:
                z.writestr(f'{root}/{label}/answer.txt', s.text)
            used = set()
            for f in s.files:
                name = logic.clean_filename(f.original_name)             # S17: a plain file name, never a path
                while name in used:
                    name = '_' + name
                used.add(name)
                try:
                    z.write(logic.file_path(f), f'{root}/{label}/{name}')
                except OSError:
                    z.writestr(f'{root}/{label}/MISSING-{name}.txt', 'This file is missing on the server.')
        z.writestr(f'{root}/submissions.csv', out.getvalue())
    return buf.getvalue()


def gradebook_csv(db: Session):
    students = list(db.scalars(select(User).where(User.class_member()).order_by(User.student_id, User.username)))
    quizzes = list(db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.kind == 'graded', Quiz.present.is_(True)).order_by(Quiz.week)))
    tasks = list(db.scalars(select(Task).where(Task.course_id == cid(), Task.active.is_(True)).order_by(Task.week, Task.id)))
    ids = [x.id for x in students] or [-1]
    attempts = list(db.scalars(select(Attempt).where(logic.graded_attempt_filter(), Attempt.quiz_id.in_([q.id for q in quizzes] or [-1]),
                                                     Attempt.user_id.in_(ids))))
    subs = {(s.task_id, s.user_id): s for s in db.scalars(select(Submission).where(Submission.task_id.in_([t.id for t in tasks] or [-1]),
                                                                                   Submission.user_id.in_(ids)))}
    by = {}
    for a in attempts:
        by.setdefault((a.quiz_id, a.user_id), []).append(a)
    best = {k: logic.best_for_grade(v)[0] for k, v in by.items()}      # the same attempt the grade book counts
    buf = io.StringIO()
    w = SafeWriter(buf)
    w.writerow(['student_id', 'username', 'name', 'team', 'active'] + [f'W{q.week:02d} quiz %' for q in quizzes]
               + [f'Task {t.id}: {t.title} (/{t.max_points:g})' for t in tasks])
    for s in students:
        row = [s.student_id, s.username, s.full_name, s.team or '', s.active]
        for q in quizzes:
            a = best.get((q.id, s.id))
            row.append((f'{a.percent}' + ('*' if a.needs_grading else '')) if a else '')
        for t in tasks:
            sub = subs.get((t.id, s.id))
            g = logic.effective_grade(sub) if sub else None
            row.append('' if not logic.task_visible(t, s) else (g if g is not None else ('submitted' if sub else 'missing')))
        w.writerow(row)
    return buf.getvalue()
