"""Overall grades from the course weighting: each category's score, then the weighted total.

A category's score is the percentage earned over its items: home tasks with that category
(grade after any late penalty / task maximum), and for 'quizzes' each graded quiz's best attempt.
"To date" counts only items already marked and renormalises over categories that have marks.
"Final" counts every assigned item, unmarked ones as 0, out of 100%.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import logic, settings
from .models import Attempt, Quiz, Submission, Task, User
from .ctx import course_id as cid


def compute(db: Session, students, for_student=False):
    """for_student: leave out graded quizzes whose results are not released yet."""
    weights = settings.get(db, 'weights')
    tasks = [t for t in db.scalars(select(Task).where(Task.course_id == cid(), Task.active.is_(True))) if t.category != 'other']
    quizzes = [q for q in db.scalars(select(Quiz).where(Quiz.course_id == cid(), Quiz.kind == 'graded', Quiz.present.is_(True))) if not for_student or logic.results_visible(q)]
    ids = [s.id for s in students]
    subs = {(x.task_id, x.user_id): x for x in db.scalars(select(Submission).where(Submission.user_id.in_(ids)))} if ids else {}
    best = {}
    qids = [q.id for q in quizzes]
    for a in (db.scalars(select(Attempt).where(logic.graded_attempt_filter(), Attempt.user_id.in_(ids), Attempt.quiz_id.in_(qids or [-1])))
              if ids else []):
        k = (a.quiz_id, a.user_id)
        if a.needs_grading:
            continue
        if k not in best or a.percent > best[k]:
            best[k] = a.percent
    out = {}
    applies = logic.quiz_filter(db)                 # 2.17.0: a make-up counts in place of the quiz it replaces, never both
    for s in students:
        cats = {}
        for w in weights:
            earned = marked_max = all_max = 0.0
            items = []
            if w['key'] == 'quizzes':
                for q in quizzes:
                    if not applies(q, s.id):
                        continue
                    p = best.get((q.id, s.id))
                    all_max += 100
                    if p is not None:
                        earned += p
                        marked_max += 100
                    items.append((q.title, p, 100))
            else:
                for t in tasks:
                    if t.category != w['key'] or not logic.task_visible(t, s):
                        continue
                    sub = subs.get((t.id, s.id))
                    g = logic.effective_grade(sub) if sub else None
                    all_max += t.max_points
                    if g is not None:
                        earned += g
                        marked_max += t.max_points
                    items.append((t.title, g, t.max_points))
            cats[w['key']] = {'to_date': round(100 * earned / marked_max, 1) if marked_max else None,
                              'final': round(100 * earned / all_max, 1) if all_max else None, 'items': items}
        marked = [w for w in weights if cats[w['key']]['to_date'] is not None and w['weight'] > 0]
        wsum = sum(w['weight'] for w in marked)
        to_date = round(sum(w['weight'] * cats[w['key']]['to_date'] for w in marked) / wsum, 1) if wsum else None
        final = round(sum(w['weight'] * (cats[w['key']]['final'] or 0) for w in weights) / 100, 1)
        out[s.id] = {'cats': cats, 'to_date': to_date, 'final': final}
    return weights, out


def class_students(db: Session):
    return list(db.scalars(select(User).where(User.class_member()).order_by(User.student_id, User.username)))


def xlsx(db: Session):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    students = class_students(db)
    weights, res = compute(db, students)
    wb = Workbook()
    ws = wb.active
    ws.title = 'Grades'
    head = ['Student ID', 'Name', 'Username', 'Team', 'Active'] + [f'{w["label"]} ({w["weight"]:g}%)' for w in weights] \
        + ['Overall to date (%)', 'Overall final (%)']
    ws.append(head)
    for s in students:
        r = res[s.id]
        ws.append([s.student_id, s.full_name, s.username, s.team or '', 'yes' if s.active else 'no']
                  + [r['cats'][w['key']]['to_date'] for w in weights] + [r['to_date'], r['final']])
    bold, fill = Font(bold=True, color='FFFFFF'), PatternFill('solid', fgColor='1F3A5F')
    for c in ws[1]:
        c.font, c.fill, c.alignment = bold, fill, Alignment(wrap_text=True, vertical='top')
    for i, _ in enumerate(head, 1):
        ws.column_dimensions[get_column_letter(i)].width = 14 if i > 5 else (24 if i == 2 else 14)
    ws.freeze_panes = 'C2'
    w2 = wb.create_sheet('Weighting')
    w2.append(['Key', 'Category', 'Weight (%)'])
    for w in weights:
        w2.append([w['key'], w['label'], w['weight']])
    w2.append(['', 'Total', sum(w['weight'] for w in weights)])
    w3 = wb.create_sheet('Items')
    w3.append(['Student ID', 'Name', 'Category', 'Item', 'Score', 'Out of'])
    for s in students:
        for w in weights:
            for title, g, mx in res[s.id]['cats'][w['key']]['items']:
                w3.append([s.student_id, s.full_name, w['label'], title, g, mx])
    w4 = wb.create_sheet('About')
    w4.append(['Overall to date: weighted mean of the categories that already have marks (unmarked items left out).'])
    w4.append(['Overall final: every assigned item counts; unmarked ones count as 0; weights sum to 100%.'])
    w4.append(['Category score: marks earned / marks available in that category, as a percentage. Quizzes: best attempt per graded quiz.'])
    for wsx in (ws, w2, w3):
        for c in wsx[1]:
            c.font = Font(bold=True, color='FFFFFF') if wsx is ws else Font(bold=True)
    import io
    buf = io.BytesIO()
    from .exports import safe_workbook
    safe_workbook(wb)
    wb.save(buf)
    return buf.getvalue()
