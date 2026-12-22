"""2.12.2 (Q-4): return for revision; numbered versions kept and visible to both; individual due date; grade on the latest."""
from datetime import timedelta

from sqlalchemy import select

from app import logic
from app.models import AuditLog, Notification, Submission, SubmissionVersion, Task, now
from app.web import local_input
from conftest import make_user


def _setup(content, login, **task_kw):
    stu = make_user(content, 'stu')
    make_user(content, 'teach', role='faculty')
    t = Task(course_id=1, title='Gate 1', description='Write it.', max_points=10, due_at=now() + timedelta(days=1), **task_kw)
    content.add(t)
    content.commit()
    s = login('stu')
    s.post(f'/student/task/{t.id}', {'text': 'First draft'}, files=[('files', ('draft1.pdf', b'%PDF-1.4 one', 'application/pdf'))])
    sub = content.scalar(select(Submission).where(Submission.task_id == t.id))
    return stu, t, s, login('teach'), sub


def test_return_resubmit_versions_kept_and_visible_to_both(content, login, monkeypatch):
    monkeypatch.setattr('app.jobs.enqueue', lambda *a, **k: None)
    stu, t, s, te, sub = _setup(content, login)
    te.post(f'/teacher/submission/{sub.id}/grade', {'grade': '4', 'feedback': 'The problem is not stated.'})
    due = now() + timedelta(days=5)
    r = te.post(f'/teacher/submission/{sub.id}/return', {'note': 'State the problem in one sentence.', 'due': local_input(due)})
    assert r.status_code == 303
    content.expire_all()
    sub = content.get(Submission, sub.id)
    assert sub.revision_state == 'returned' and sub.grade is None and sub.graded_at is None
    v1 = content.scalar(select(SubmissionVersion).where(SubmissionVersion.submission_id == sub.id))
    assert (v1.number, v1.grade, v1.feedback, v1.return_note) == (1, 4, 'The problem is not stated.', 'State the problem in one sentence.')
    assert content.scalar(select(Notification).where(Notification.user_id == stu.id, Notification.key == f'revise:{sub.id}:1'))
    page = s.get(f'/student/task/{t.id}').text
    assert 'Returned for revision' in page and 'State the problem in one sentence.' in page
    assert 'Returned for revision' in s.get('/student').text or 'Revise' in s.get('/student').text           # in To-do
    s.post(f'/student/task/{t.id}', {'text': 'Second draft'}, files=[('files', ('draft2.pdf', b'%PDF-1.4 two', 'application/pdf'))])
    content.expire_all()
    sub = content.get(Submission, sub.id)
    assert sub.version == 2 and sub.revision_state == 'resubmitted' and sub.text == 'Second draft'          # AC1
    vs = logic.versions(content, sub)
    assert [v.number for v in vs] == [1]
    page = s.get(f'/student/task/{t.id}').text
    assert 'Version 2' in page and 'Earlier versions' in page and 'First draft' in page                      # visible to the student
    tpage = te.get(f'/teacher/submission/{sub.id}').text
    assert 'Earlier versions' in tpage and 'First draft' in tpage and 'draft1.pdf' in tpage                  # and to the teacher
    assert s.get(f'/file/v/{vs[0].id}/0').content == b'%PDF-1.4 one'                                          # old file still there
    assert te.get(f'/file/v/{vs[0].id}/0').status_code == 200
    make_user(content, 'other')
    assert login('other').get(f'/file/v/{vs[0].id}/0').status_code == 404
    assert content.scalar(select(AuditLog).where(AuditLog.action == 'submission_return'))


def test_grade_applies_to_latest_unless_teacher_chooses(content, login, monkeypatch):
    monkeypatch.setattr('app.jobs.enqueue', lambda *a, **k: None)
    stu, t, s, te, sub = _setup(content, login)
    te.post(f'/teacher/submission/{sub.id}/grade', {'grade': '7', 'feedback': 'Good start.'})
    te.post(f'/teacher/submission/{sub.id}/return', {'note': 'Add evidence.', 'due': local_input(now() + timedelta(days=3))})
    s.post(f'/student/task/{t.id}', {'text': 'Worse second try'})
    te.post(f'/teacher/submission/{sub.id}/grade', {'grade': '5', 'feedback': 'Weaker.'})
    content.expire_all()
    assert content.get(Submission, sub.id).grade == 5                                                       # AC2: latest
    te.post(f'/teacher/submission/{sub.id}/use-version', {'number': '1'})
    content.expire_all()
    s2 = content.get(Submission, sub.id)
    assert s2.grade == 7 and s2.feedback == 'Good start.' and s2.graded_at is not None                       # teacher's choice


def test_late_flag_uses_the_individual_due_date(content, login, monkeypatch):
    monkeypatch.setattr('app.jobs.enqueue', lambda *a, **k: None)
    stu, t, s, te, sub = _setup(content, login, late_policy='block')
    t.due_at = now() - timedelta(hours=1)                                                                   # the task deadline passed
    content.commit()
    assert logic.submission_blocked(t, sub) is not None
    te.post(f'/teacher/submission/{sub.id}/return', {'note': 'Fix section 2.', 'due': local_input(now() + timedelta(days=2))})
    content.expire_all()
    s.post(f'/student/task/{t.id}', {'text': 'Fixed'})
    content.expire_all()
    sub = content.get(Submission, sub.id)
    assert sub.version == 2 and sub.is_late is False                                                        # AC3
    assert te.post(f'/teacher/submission/{sub.id}/return', {'note': 'x', 'due': local_input(now() - timedelta(days=1))}).status_code == 303
    content.expire_all()
    assert content.get(Submission, sub.id).revision_state == 'resubmitted'                                  # a past date is refused


def test_ai_and_similarity_results_reset_for_the_latest_version(content, login, monkeypatch):
    monkeypatch.setattr('app.jobs.enqueue', lambda *a, **k: None)
    stu, t, s, te, sub = _setup(content, login)
    sub.ai_score, sub.ai_feedback, sub.embedding = 6, 'AI said', [0.1, 0.2]
    content.commit()
    te.post(f'/teacher/submission/{sub.id}/return', {'note': 'Redo.', 'due': local_input(now() + timedelta(days=2))})
    s.post(f'/student/task/{t.id}', {'text': 'New'})
    content.expire_all()
    sub = content.get(Submission, sub.id)
    assert sub.ai_score is None and sub.embedding is None                                                   # AC4: run on the latest


def test_returned_work_is_not_in_the_marking_queue_and_tas_cannot_return(content, login, monkeypatch):
    monkeypatch.setattr('app.jobs.enqueue', lambda *a, **k: None)
    stu, t, s, te, sub = _setup(content, login)
    make_user(content, 'helper', role='ta')
    assert login('helper').post(f'/teacher/submission/{sub.id}/return', {'note': 'x', 'due': local_input(now() + timedelta(days=2))}).status_code == 403
    te.post(f'/teacher/submission/{sub.id}/return', {'note': 'Redo.', 'due': local_input(now() + timedelta(days=2))})
    content.expire_all()
    q = select(Submission).where(Submission.graded_at.is_(None), logic.awaiting_marking())
    assert sub.id not in {x.id for x in content.scalars(q)}


def test_plain_resubmission_before_marking_keeps_the_first_version(content, login, monkeypatch):
    monkeypatch.setattr('app.jobs.enqueue', lambda *a, **k: None)
    stu, t, s, te, sub = _setup(content, login)
    te.post(f'/teacher/submission/{sub.id}/grade', {'grade': '', 'feedback': 'Feedback only: add a diagram.'})
    s.post(f'/student/task/{t.id}', {'text': 'With a diagram'})
    content.expire_all()
    sub = content.get(Submission, sub.id)
    v = logic.versions(content, sub)
    assert sub.version == 2 and v[0].feedback == 'Feedback only: add a diagram.' and v[0].text == 'First draft'
    assert sub.files and sub.files[0].original_name == 'draft1.pdf'                                         # no new files: kept
    assert s.get(f'/replies/submission/{sub.id}').status_code == 200                                         # QW-2 thread stays
