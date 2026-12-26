"""2.16.0: the "first-time teacher builds a course from scratch" demonstration, in its own demo environment.

It is apart from the Software Engineering demo (its own DemoEnv, snapshots and inbox mail), so loading or restoring one never
touches the other. The scenario starts with an empty course CSE-4105 Software Project Management in a demo Spring 2027 term,
no teacher and no students. The administrator (the presenter) adds the teacher by email; the LMS makes her account (a demo
account, because the course is a demo course) and the invitation lands in the demo inbox. The Demo Centre offers the two files
the video needs: the student list the administrator hands over (.xlsx, 10 students) and a filled course setup template.
A late student signs up with the course join code (an address at the demo domain).
"""
import io
from datetime import date

from sqlalchemy import select

from ..models import Course, CourseMember, DemoEnv, Term, User, now
from . import ownership as O

CODE = 'se-newcourse'
NAME = 'New course from scratch (CSE-4105)'
COURSE = ('CSE-4105', 'Software Project Management', 'Computer Science and Engineering')
TERM = ('Spring 2027 (demo)', date(2027, 1, 17), date(2027, 5, 13))
DOMAIN = 'demo.example'
TEACHER = ('Dilruba Khanam', f'dilruba.khanam@{DOMAIN}')     # no name here is used by the Software Engineering demo
STUDENTS = [('2027-4101', 'Kamrul Hasan'), ('2027-4102', 'Tahmina Akter'), ('2027-4103', 'Sabbir Rahman'), ('2027-4104', 'Lamia Ferdous'),
            ('2027-4105', 'Imran Kabir'), ('2027-4106', 'Nadia Sultana'), ('2027-4107', 'Jubayer Alam'), ('2027-4108', 'Sharmin Nahar'),
            ('2027-4109', 'Tanvir Ahmed'), ('2027-4110', 'Rumana Chowdhury')]
LATE = ('2027-4111', 'Rafi Islam')
SNAP_START = 'CSE-4105: start (empty course, no teacher yet)'
SNAP_TEACHER = 'CSE-4105: teacher signed in (course still empty)'


def email_of(name):
    return '.'.join(name.lower().split()) + '@' + DOMAIN


def env(db, create=False):
    e = db.scalar(select(DemoEnv).where(DemoEnv.code == CODE))
    if e is None and create:
        e = DemoEnv(code=CODE, name=NAME, version=1, stage='start', status='empty')
        db.add(e)
        db.flush()
    return e


def course(db, e):
    return db.scalar(select(Course).where(Course.demo_env_id == e.id)) if e else None


def teacher(db, e):
    return db.scalar(select(User).where(User.demo_env_id == e.id, User.email == TEACHER[1])) if e else None


def build(db, with_teacher=False):
    """Reset the scenario: the empty course (and, with_teacher, the teacher already in it, as after her first sign-in)."""
    from .. import courses
    from ..security import hash_password, random_password
    e = env(db, create=True)
    deleted = O.delete_owned(db, O.owned(db, e.id))
    db.flush()
    t = Term(name=TERM[0], start=TERM[1], end=TERM[2], position=98, demo_env_id=e.id)
    db.add(t)
    db.flush()
    c = courses.new_course(db, code=COURSE[0], title=COURSE[1], department=COURSE[2], institution='MBSTU', term_id=t.id, status='active',
                           settings={}, branding={})
    c.demo_env_id = e.id
    db.flush()
    if with_teacher:
        u = User(username=TEACHER[1], email=TEACHER[1], full_name=TEACHER[0], role='faculty', roles=['faculty'],
                 password_hash=hash_password(random_password()), must_change_password=False, email_verified=True, demo_env_id=e.id)
        db.add(u)
        db.flush()
        courses.enrol(db, u, c.id, 'faculty')
    e.stage, e.status = ('teacher' if with_teacher else 'start'), 'active'
    e.anchor_at = e.generated_at = e.updated_at = now()
    db.flush()
    return c, deleted


def personas(db, e):
    """[(group, [(user, note)])] for the persona switcher (who exists depends on how far the journey went)."""
    us = list(db.scalars(select(User).where(User.demo_env_id == e.id).order_by(User.full_name)))
    staff = [(u, 'Teacher (faculty)') for u in us if 'faculty' in (u.roles or [])]
    studs = [(u, 'Joined with the course code' if u.email == email_of(LATE[1]) else '') for u in us if 'student' in (u.roles or [])]
    return [('Teacher', staff), ('Students', studs)]


def persona_by_key(db, e, key):
    if key == 'teacher':
        return teacher(db, e)
    if key == 'late':
        return db.scalar(select(User).where(User.demo_env_id == e.id, User.email == email_of(LATE[1])))
    return None


def stats(db, e):
    c = course(db, e)
    if not c:
        return None
    from ..models import Announcement, DemoMail, Task
    roles = {}
    for m in db.scalars(select(CourseMember).where(CourseMember.course_id == c.id, CourseMember.active.is_(True))):
        roles[m.role] = roles.get(m.role, 0) + 1
    return {'course': c, 'teacher': teacher(db, e), 'students': roles.get('student', 0),
            'assignments': len(list(db.scalars(select(Task.id).where(Task.course_id == c.id)))),
            'announcements': len(list(db.scalars(select(Announcement.id).where(Announcement.course_id == c.id)))),
            'mail': len(list(db.scalars(select(DemoMail.id).where(DemoMail.demo_env_id == e.id))))}


# ---------------------------------------------------------------- the two files of the video
def _save(wb):
    from ..exports import safe_workbook
    buf = io.BytesIO()
    safe_workbook(wb)
    wb.save(buf)
    return buf.getvalue()


def students_xlsx():
    """The student list the administrator gives the teacher (the same columns as the LMS's student list template)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = 'Students'
    ws.append(['student_id', 'name', 'email', 'team'])
    for sid, name in STUDENTS:
        ws.append([sid, name, email_of(name), ''])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for col, w in zip('ABCD', (14, 26, 34, 10)):
        ws.column_dimensions[col].width = w
    return _save(wb)


WEEKS = ['Introduction to project management', 'Project selection, charter and scope', 'Work breakdown structure', 'Estimation',
         'Scheduling: critical path and Gantt charts', 'Risk management', 'Agile delivery: Scrum and Kanban', 'Mid-term review',
         'Teams and stakeholders', 'Quality and metrics', 'Monitoring and control: earned value', 'Closure and retrospective']


def course_setup_xlsx():
    """A filled course setup template for CSE-4105 (way 1 of the video): every sheet the LMS reads."""
    from openpyxl import Workbook
    from .. import coursebook as CB
    from ..routes import courseplan as CP
    wb = Workbook()
    ws = wb.active
    ws.title = 'Read me'
    ws.append(['CSE-4105 Software Project Management: course setup (demonstration data). Upload it on Course setup › Guided setup › Excel.'])
    ws = wb.create_sheet('Course')
    ws.append(['Field', 'Value'])
    for row in (('Code', COURSE[0]), ('Title', COURSE[1]), ('Department', COURSE[2]), ('Unit', 'Week'), ('Number of units', 12),
                ('Streams (comma separated)', 'Lecture, Lab')):
        ws.append(list(row))
    ws = wb.create_sheet('Weeks')
    ws.append(CP.WEEK_COLS)
    for i, title in enumerate(WEEKS, 1):
        ws.append([i, title, f'Lecture: {title.lower()}', 'Lab: apply it to the team project', '', 'Course textbook, chapter ' + str(i),
                   {2: 'A1 Project charter', 5: 'A2 WBS and schedule', 6: 'A3 Risk register', 12: 'A4 Final project report'}.get(i, ''),
                   'Yes', '', 'Yes'])
    ws = wb.create_sheet('Outcomes')
    ws.append(['CO', 'Description', 'Programme outcomes (PO)', 'Assessed in'])
    for row in (('CO1', 'Define a project\'s scope, charter and work breakdown structure.', 'PO1, PO11', 'A1, A2'),
                ('CO2', 'Estimate and schedule a software project with the critical path method.', 'PO2, PO11', 'A2, Mid-term'),
                ('CO3', 'Identify, analyse and plan responses to project risks.', 'PO2, PO9', 'A3'),
                ('CO4', 'Plan, monitor and close a project as a team, using agile and earned value methods.', 'PO9, PO10, PO11', 'A4, Final')):
        ws.append(list(row))
    ws = wb.create_sheet('Assessment')
    ws.append(['Key', 'Component', 'Weight (%)'])
    for row in (('assignments', 'Individual and team assignments (A1–A3)', 20), ('project', 'Final team project (A4)', 30),
                ('midterm', 'Mid-term examination', 20), ('final', 'Final examination', 30)):
        ws.append(list(row))
    ws = wb.create_sheet('About')
    ws.append(['Field', 'Text'])
    for row in (('Description', 'How software projects are selected, planned, estimated, scheduled, run and closed, by plan-driven and agile methods. '
                                'Students run a team project through the whole life cycle.'),
                ('Syllabus and organisation', 'Twelve weeks: one lecture and one lab a week. Teams of four from week 2.'),
                ('Schedule', 'Lectures Sunday 10:00; labs Tuesday 14:00.'),
                ('Reading list', 'A Guide to the Project Management Body of Knowledge (PMBOK); The Scrum Guide.'),
                ('Course policies', 'Late work loses 10% a day up to three days. AI use must be disclosed in each submission.')):
        ws.append(list(row))
    ws = wb.create_sheet('Assignments')
    ws.append(CB.ASSIGN_COLS)
    for row in (('A1', 'A1 Project charter and scope', 2, 'assignments', '', '2027-01-31 23:59', 10, 'Individual', 'File', 'Penalty', 10, 'No',
                 'Write a one-page charter for your project idea: goal, scope (in and out), stakeholders, success measures.'),
                ('A2', 'A2 WBS and schedule', 5, 'assignments', '2027-02-14 09:00', '2027-02-21 23:59', 10, 'Team', 'File', 'Penalty', 10, 'No',
                 'A work breakdown structure to three levels, estimates for each work package and a Gantt chart with the critical path.'),
                ('A3', 'A3 Risk register', 6, 'assignments', '2027-02-21 09:00', '2027-03-07 23:59', 10, 'Team', 'File', 'Accept', 0, 'Yes',
                 'At least ten risks with probability, impact, owner and a response for each.'),
                ('A4', 'A4 Final project report', 12, 'project', '', '2027-05-02 23:59', 30, 'Team', 'File', 'Block', 0, 'Yes',
                 'The project from charter to closure: plan, what happened, earned value figures and the retrospective.')):
        ws.append(list(row))
    ws = wb.create_sheet('Rubric')
    ws.append(CB.RUBRIC_COLS)
    for key, crit, cos, levels in (
            ('A1', 'Goal and scope', 'CO1', [('Excellent', 4, 'Clear goal; in and out of scope listed and justified.'), ('Developing', 2, 'Goal stated; scope vague.'), ('Missing', 0, 'No clear goal or scope.')]),
            ('A1', 'Stakeholders and success measures', 'CO1', [('Excellent', 4, 'Every stakeholder with interest and influence; measurable success.'), ('Developing', 2, 'Some stakeholders; success not measurable.'), ('Missing', 0, 'None.')]),
            ('A1', 'Writing', '', [('Clear', 2, 'One page, plain words.'), ('Unclear', 0, 'Hard to follow or too long.')]),
            ('A2', 'Work breakdown structure', 'CO1', [('Excellent', 4, 'Three levels, 100% rule kept, deliverable-based.'), ('Developing', 2, 'Two levels or gaps.'), ('Missing', 0, 'No WBS.')]),
            ('A2', 'Estimates and critical path', 'CO2', [('Excellent', 4, 'Estimates justified; critical path correct.'), ('Developing', 2, 'Estimates without reasons or path errors.'), ('Missing', 0, 'No schedule.')]),
            ('A2', 'Gantt chart', 'CO2', [('Clear', 2, 'Readable, dependencies shown.'), ('Unclear', 0, 'Missing or unreadable.')])):
        for label, pts, desc in levels:
            ws.append([key, crit, cos, label, pts, desc])
    ws = wb.create_sheet('Peer review')
    ws.append(CB.PEER_COLS)
    ws.append(['Peer review: Risk register', 'peer', 6, '2027-03-07 23:59', '2027-03-14 23:59', 'Yes', 'A3',
               'Contribution to the risk register\nCommunication\nReliability', 'What did this teammate do well?\nWhat could they do better?'])
    ws = wb.create_sheet('Materials')
    ws.append(CB.MAT_COLS)
    for row in ((1, 'What is project management? (PMI)', 'https://www.pmi.org/about/learn-about-pmi/what-is-project-management', 'Yes'),
                (3, 'Work breakdown structure', 'https://en.wikipedia.org/wiki/Work_breakdown_structure', 'No'),
                (5, 'Critical path method', 'https://en.wikipedia.org/wiki/Critical_path_method', 'Yes'),
                (7, 'The Scrum Guide', 'https://scrumguides.org/scrum-guide.html', 'Yes'),
                (11, 'Earned value management', 'https://en.wikipedia.org/wiki/Earned_value_management', 'No')):
        ws.append(list(row))
    ws = wb.create_sheet('Announcement')
    ws.append(CB.ANN_COLS)
    ws.append(['Welcome to CSE-4105', 'Welcome to Software Project Management. The course plan, week 1 and the first assignment are in the LMS. '
               'Form your team of four by the end of week 2. See you on Sunday at 10:00.'])
    return _save(wb)
