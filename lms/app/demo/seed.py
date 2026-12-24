"""Build the DEMO-SE301 semester through the application's own models, for one semester stage.

Deterministic: the same dataset version and stage give the same people, teams, scores and texts (a seeded random generator);
only the dates follow today's date, so the demo never goes stale. Every row created here belongs to the environment through
demo_env_id on its users, course and term (see ownership.py). Quiz attempts are marked by the real marking engine (quizfmt);
voids go through logic.void_attempt.
"""
import hashlib
import json
import random
import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .. import logic, quizfmt, resources, rubrics
from ..models import (Announcement, Attempt, AttemptGrant, Answer, AttendanceMark, BankComment, ClassSession, Conversation, ConversationMessage,
                      Course, CourseMember, CourseResource, DemoMail, Feedback, FormResponse, FormTemplate, Meeting, Notification, OfficeBooking,
                      OfficeSlot, PeerForm, PeerResponse, Post, Quiz, Submission, Task, TeamInvite, TeamTask, Term, Thread, TourProgress, User, now)
from . import content as C

STAGES = [('w01', 'Week 1: beginning of semester', 1), ('w03', 'Week 3: early semester', 3), ('w06', 'Week 6: mid-semester', 6),
          ('w10', 'Week 10: late semester', 10), ('w12', 'Week 12: end of semester', 12), ('done', 'Completed course', 13)]
STAGE_WEEK = {k: w for k, _, w in STAGES}
TZ = ZoneInfo('Asia/Dhaka')
NO_PASSWORD = '!demo-persona: no password; reached only through the Demo Centre'


def slug(name):
    return re.sub(r'[^a-z]+', '.', name.lower().replace("'", '')).strip('.')


class Builder:
    def __init__(self, db, env, stage):
        self.db, self.env, self.stage = db, env, stage
        self.cw = STAGE_WEEK[stage]
        self.rng = random.Random(f'demo-se301-v{C.DATASET_VERSION}-{stage}')
        self.now = now()
        today = self.now.astimezone(TZ).date()
        self.start = today - timedelta(days=(self.cw - 1) * 7 + 2)        # "today" is the Wednesday of the current week
        self.made = {}

    # ---------- time ----------
    def at(self, week, day=0, hh=9, mm=0):
        d = self.start + timedelta(days=(week - 1) * 7 + day)
        return datetime.combine(d, time(hh, mm), tzinfo=TZ)

    def due(self, week):
        return self.at(week, 6, 23, 59)

    def past(self, t):
        return t <= self.now

    def add(self, obj):
        self.db.add(obj)
        return obj

    # ---------- people, course, teams ----------
    def people(self):
        db, env = self.db, self.env
        self.term = self.add(Term(name=f'DEMO semester ({env.code})', start=self.start, end=self.start + timedelta(days=12 * 7 - 1), position=99,
                                  demo_env_id=env.id))
        db.flush()
        self.course = self.add(Course(code=C.CODE, title='Software Engineering', department='Department of Computer Science (demo)',
                                      institution='Demo University', term_id=self.term.id, status='active', join_code=None,
                                      demo_env_id=env.id, settings={}, branding={}))
        db.flush()
        self.staff = {}
        for key, name, role, local, group in C.STAFF:
            roles = [role]
            u = self.add(User(username=f'{local}@{C.DOMAIN}', email=f'{local}@{C.DOMAIN}', full_name=name, role=role, roles=roles,
                              password_hash=NO_PASSWORD, must_change_password=False, email_verified=True, demo_env_id=env.id,
                              created_at=self.at(1, -14), last_login_at=self.at(max(1, self.cw), 1, 8) if self.cw > 1 else None))
            self.staff[key] = (u, group)
        db.flush()
        names = [(k, n) for k, n, _ in C.FEATURED] + [(slug(n), n) for n in C.OTHERS]
        self.students = []
        for i, (key, name) in enumerate(names):
            ability = {'emma': .95, 'alex': .78, 'liam': .38, 'noah': .82, 'olivia': .74, 'ethan': .72, 'sofia': .7, 'mia': .66, 'ava': .7}.get(
                key, round(min(.97, max(.3, self.rng.gauss(.7, .15))), 2))
            diligence = {'liam': .45, 'emma': 1.0}.get(key, round(min(1, max(.55, self.rng.gauss(.88, .1))), 2))
            local = slug(name)
            late_join = key == 'mia' and self.cw > 2
            joined = self.at(max(1, self.cw - 1), 0) if late_join else self.at(1, -7)
            u = self.add(User(username=f'{local}@{C.DOMAIN}', email=f'{local}@{C.DOMAIN}', full_name=name, role='student', roles=['student'],
                              student_id_default=f'DEMO-{24001 + i}', password_hash=NO_PASSWORD, must_change_password=False, email_verified=True,
                              demo_env_id=env.id, created_at=joined,
                              last_login_at=None if key == 'ava' else self.at(self.cw, 1, 20) if self.cw > 1 else None))
            self.students.append({'key': key, 'u': u, 'ability': ability, 'diligence': diligence, 'joined': joined, 'late': late_join,
                                  'group': 'Tutorial ' + 'ABC'[i % 3]})
        db.flush()
        self.by = {s['key']: s for s in self.students}
        for s in self.students:
            self.add(CourseMember(course_id=self.course.id, user_id=s['u'].id, role='student', student_id=s['u'].student_id_default,
                                  section=s['group'], created_at=s['joined']))
        for key, (u, group) in self.staff.items():
            if u.role in ('faculty', 'ta'):
                self.add(CourseMember(course_id=self.course.id, user_id=u.id, role=u.role, section=group, created_at=self.at(1, -14)))
        db.flush()

    def teams(self):
        order = ['emma', 'noah', 'liam', 'ethan'] + [s['key'] for s in self.students if s['key'] not in
                                                    ('emma', 'noah', 'liam', 'ethan', 'alex', 'sofia', 'olivia', 'mia', 'ava')]
        unplaced = ['sofia', 'olivia', 'mia', 'ava', order.pop(), order.pop()]
        self.unplaced = unplaced
        plan = {}
        pool = [k for k in order if k not in ('emma', 'noah', 'liam', 'ethan')]
        firsts = {1: 'emma', 2: 'noah', 3: 'liam', 4: 'ethan'}
        for n, size in enumerate(C.TEAM_SIZES, start=1):
            team = f'Team {n:02d}'
            members = [firsts[n]] if n in firsts else []
            if n == 2:
                members.append('alex')
            while len(members) < size:
                members.append(pool.pop(0))
            plan[team] = members
        share = {1: .35, 3: .8}.get(self.cw, 1.0)              # at the start of term fewer teams have formed
        roles = ['Product owner', 'Scrum master', 'Developer', 'Quality lead']
        self.team_of = {}
        for team, members in plan.items():
            keep = members if share >= 1 or team == 'Team 02' else members[:max(1, round(len(members) * share))]
            for i, k in enumerate(keep):
                self.team_of[k] = team
                m = self.db.scalar(select(CourseMember).where(CourseMember.course_id == self.course.id, CourseMember.user_id == self.by[k]['u'].id,
                                                             CourseMember.role == 'student'))
                m.team, m.team_role = team, roles[i % 4]
        self.plan = plan
        names = list(plan)
        self.settings(names)

    def settings(self, team_names):
        cw = self.cw
        deadline = self.due(6 if cw <= 6 else 6)
        weights = [{'key': k, 'label': t.split(': ', 1)[1], 'weight': w} for k, t, _, w, *_ in C.ASSIGNMENTS]
        weights += [{'key': 'quizzes', 'label': 'Online quizzes', 'weight': 15}, {'key': 'reflections', 'label': 'Weekly reflections', 'weight': 10}]
        week_content = {}
        for w, (topic, intro, objectives, lecture, reading, tutorial, practical, team) in enumerate(C.WEEKS, start=1):
            week_content[str(w)] = {'title': topic, 'intro': intro, 'objectives': objectives, 'lecture': lecture, 'reading': reading,
                                    'tutorial': tutorial, 'practical': practical, 'team': team}
        self.course.settings = {
            'demo': True, 'coordinator': self.staff['coord'][0].id,
            'description': 'This course introduces contemporary Software Engineering principles, requirements analysis, software design, '
                           'collaborative development, testing, project management, professional communication and reflective practice. '
                           'Students take part in a semester-long team project and complete individual and team assessments.',
            'outcomes': C.OUTCOMES, 'credit_points': 6, 'level': 'Undergraduate, year 3', 'delivery': 'Blended', 'language': 'English',
            'calendar': {'weeks': 12, 'holidays': []}, 'structure': {'unit': 'Week', 'titles': {str(i + 1): w[0] for i, w in enumerate(C.WEEKS)}, 'streams': []},
            'week_content': week_content, 'weights': weights, 'teams': team_names,
            'team_rules': {'self_formation': True, 'mode': 'open', 'min_size': 3, 'max_size': 4, 'deadline': deadline.isoformat(), 'locked': False,
                           'allow_create': True, 'allow_invite': True, 'opens_at': None, 'show_names': True, 'locked_teams': list(C.LOCKED_TEAMS),
                           'roles': ['Product owner', 'Scrum master', 'Developer', 'Quality lead'], 'student_teams': ['Team 02'],
                           'repos': {}},
            'features': {'materials': True, 'assignments': True, 'quizzes': True, 'teams': True, 'workspace': True, 'meetings': True,
                         'reflections': True, 'templates': True, 'peer_feedback': True, 'discussions': True, 'github': False,
                         'analytics': True, 'reminders': False},
            'digest': {'enabled': False, 'recipients': [], 'time': '08:00'},
            'projects': {f'Team {i + 1:02d}': p for i, p in enumerate(C.PROJECTS)},
        }

    # ---------- assessments ----------
    def assignments(self):
        coord = self.staff['coord'][0]
        tas = {g: u for u, g in self.staff.values() if g}
        self.tasks = {}
        for key, title, week, weight, mx, team, outcomes, brief, deliverables, rubric in C.ASSIGNMENTS:
            rows = '\n'.join(f'| {c} | {p} | {d} |' for c, p, d in rubric)
            desc = (f'{brief}\n\n**Learning outcomes:** {outcomes}\n\n**Deliverables:** {deliverables}\n\n'
                    f'**Ownership:** {"team (each member submits the team document; marks are per person)" if team else "individual"}\n\n'
                    f'**Weight:** {weight}% · **Maximum:** {mx} marks · **Due:** Sunday of week {week}, 23:59 (Asia/Dhaka, course time) · '
                    f'**Format:** text and up to 3 files (PDF, DOCX, ZIP)\n\n| Criterion | Marks | What earns full marks |\n|---|---|---|\n{rows}\n\n'
                    'Feedback is released when your teacher has reviewed the marks.')
            t = self.add(Task(course_id=self.course.id, category=key, title=title, description=desc, week=week, due_at=self.due(week),
                              late_policy='penalty', late_penalty=10, max_points=mx, allow_files=True, created_by=coord.id,
                              created_at=self.at(max(1, week - 2), 0, 8),
                              rubric=f'| Criterion | Marks | What earns full marks |\n|---|---|---|\n{rows}'))   # 2.12.11: a real Markdown table
            self.tasks[key] = t
        self.db.flush()
        for key, title, week, weight, mx, team, *_ in C.ASSIGNMENTS:
            t = self.tasks[key]
            for s in self.students:
                self.submission(t, s, key, week, mx, tas[s['group']], coord)

    def submission(self, t, s, key, week, mx, ta, coord):
        k, cw, rng = s['key'], self.cw, self.rng
        if s['late'] and week < cw - 1 or k == 'ava' and week >= cw:
            return
        if week > cw:
            return
        if week == cw and not (rng.random() < .3 or k in ('emma',)):
            return
        if k == 'liam' and week in (3, 5, 10):
            return
        if week < cw and rng.random() > s['diligence']:
            return                                               # missing
        late = week < cw and rng.random() < .12 and k != 'emma'
        when = t.due_at + timedelta(hours=rng.randint(3, 40)) if late else t.due_at - timedelta(hours=rng.choice([1, 3, 20, 48, 70]))
        if when > self.now:
            when = self.now - timedelta(hours=rng.randint(1, 20))
        team = self.team_of.get(k)
        proj = self.course.settings['projects'].get(team, 'the team project') if team else 'my project idea'
        text = {'a1': f'Requirements specification for {proj}.\n\nUS-1 As a student I want to book a room so that my team can meet. Acceptance: '
                      'booking confirmed within 2 seconds; double bookings rejected.\nUS-2 As an administrator I want to block rooms for exams.\n'
                      'NFR-1 The system supports 300 concurrent users. NFR-2 Data is backed up daily.',
                'a2': f'Architecture summary for {proj}: layered web application (presentation, services, data). ADR-1: relational database '
                      'for bookings (consistency). ADR-2: REST API between client and services. Quality attributes: availability, usability.',
                'a3': f'Implementation milestone for {proj}: repository link, screenshots of the booking flow, contribution statement.',
                'a4': f'Test plan for the {proj} search component: 14 test cases (equivalence classes and boundaries), 2 defects found.',
                'a5': f'Final project report for {proj}, slides and individual reflection.'}[key]
        sub = self.add(Submission(task_id=t.id, user_id=s['u'].id, text=text, submitted_at=when, is_late=late))
        score = max(.2, min(1.0, rng.gauss(s['ability'], .08)))
        grade = round(mx * score * 2) / 2
        band = 0 if score >= .88 else 1 if score >= .72 else 2 if score >= .55 else 3
        fb = C.FEEDBACK[key][band]
        recent = week == cw - 1
        if week < cw - 1 or (week < cw and cw == 13):
            sub.grade, sub.feedback, sub.graded_by, sub.graded_at = grade, fb, coord.id, t.due_at + timedelta(days=rng.randint(3, 6))
        elif recent:
            r = rng.random()
            if k in ('alex',):
                r = .9                                           # awaiting marking: the TA demo
            if k in ('noah',):
                r = .5                                           # provisional mark: the faculty approval demo
            if r < .4:
                sub.grade, sub.feedback, sub.graded_by, sub.graded_at = grade, fb, coord.id, self.now - timedelta(hours=rng.randint(2, 30))
            elif r < .72:
                sub.prov_grade, sub.prov_feedback, sub.prov_by, sub.prov_at = grade, fb, ta.id, self.now - timedelta(hours=rng.randint(2, 30))
        if sub.graded_at and sub.graded_at > self.now:
            sub.graded_at = self.now - timedelta(hours=1)

    def quizzes(self):
        self.quiz = {}
        for n, (week, title, questions) in enumerate(C.QUIZZES, start=1):
            content = {'format': 2, 'week': week, 'kind': 'graded', 'title': title, 'questions': questions}
            errors, _ = quizfmt.validate(content, 'graded')
            assert not errors, (title, errors)
            q = self.add(Quiz(course_id=self.course.id, source='portal', key=f'demo/quiz-{n:02d}', week=week, kind='graded', set_no=0, title=title,
                              content=content, content_hash=hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest(),
                              source_path='demo', present=True, locked=False, opens_at=self.at(week, 0, 8), closes_at=self.due(week),
                              max_attempts=1, show_results='after_release', results_released=week < self.cw, release_level='full',
                              synced_at=self.at(1, -14), updated_at=self.at(max(1, week - 1), 0)))
            self.quiz[n] = q
        self.db.flush()
        coord = self.staff['coord'][0]
        for n, q in self.quiz.items():
            if q.week > self.cw:
                continue
            for s in self.students:
                self.attempts(q, s, n, coord)

    def responses(self, q, ability):
        out = {}
        for x in q.content['questions']:
            ok, t = self.rng.random() < ability, x['type']
            if t == 'single':
                out[x['id']] = x['answer'] if ok else (x['answer'] + 1) % len(x['options'])
            elif t == 'multiple':
                out[x['id']] = sorted(x['answer']) if ok else sorted(x['answer'])[:-1] or [0]
            elif t == 'true_false':
                out[x['id']] = x['answer'] if ok else not x['answer']
            elif t == 'short_answer':
                out[x['id']] = x['accepted'][0] if ok else 'not sure'
            elif t == 'matching':
                n = len(x['pairs'])
                out[x['id']] = list(range(n)) if ok else list(range(1, n)) + [0]
            elif t == 'ordering':
                n = len(x['items'])
                out[x['id']] = {str(i): i + 1 for i in range(n)} if ok else {str(i): (i + 1) % n + 1 for i in range(n)}
            elif t == 'fill_blank':
                out[x['id']] = [b[0] for b in x['blanks']] if ok else ['?' for _ in x['blanks']]
            elif t == 'open':
                out[x['id']] = ('Validating requirements with stakeholders catches misunderstandings early, when they are cheap to fix. It also '
                                'builds a shared understanding of what "done" means.') if ok else 'So that they agree.'
        return out

    def make_attempt(self, q, s, number, started, submitted=True, graded=True, resp=None):
        a = self.add(Attempt(quiz_id=q.id, user_id=s['u'].id, number=number, snapshot=q.content, seed=self.rng.randint(0, 10 ** 6),
                             started_at=started))
        self.db.flush()
        if not submitted:
            return a
        resp = resp if resp is not None else self.responses(q, s['ability'])
        result = quizfmt.grade(q.content, resp)
        for i, x in enumerate(q.content['questions']):
            r = result['results'][x['id']]
            ans = Answer(question_id=x['id'], position=i, response=resp[x['id']], status=r['status'], auto_points=r['points'], max_points=r['max'])
            if r['status'] == 'manual' and graded:
                ans.manual_points = round(r['max'] * (1 if s['ability'] > .6 else .5), 1)
                ans.feedback = 'Clear and specific.' if s['ability'] > .6 else 'Give a reason as well as the claim.'
                ans.status = 'graded'
            a.answers.append(ans)
        a.status, a.submitted_at = 'submitted', started + timedelta(minutes=self.rng.randint(12, 35))
        a.auto_points, a.max_score = result['points'], result['max']
        logic.recompute(a)
        if graded and not a.needs_grading and any(x['type'] == 'open' for x in q.content['questions']):
            a.graded_by, a.graded_at = self.staff['coord'][0].id, a.submitted_at + timedelta(days=2)
        return a

    def attempts(self, q, s, n, coord):
        k, rng, current = s['key'], self.rng, q.week == self.cw
        if s['late'] and q.week < self.cw - 1 or k == 'ava' or (k == 'liam' and n == 2):
            return
        p = .45 if current else s['diligence'] * .95
        if k in ('ethan', 'emma') or rng.random() < p:
            start = q.opens_at + timedelta(hours=rng.randint(2, 100))
            if current:
                start = min(start, self.now - timedelta(minutes=50))
            if current and k == 'olivia':                        # an attempt in progress right now
                self.make_attempt(q, s, 1, self.now - timedelta(minutes=8), submitted=False)
                return
            graded = not current or rng.random() < .5
            a = self.make_attempt(q, s, 1, start, graded=graded)
            if k == 'ethan' and n == 2 and q.week < self.cw:     # a voided attempt and its replacement (history)
                with_rules = logic.void_attempt(self.db, a.id, coord, 'Technical problem: the page reloaded and the answers were lost.')
                assert with_rules[0] is not None
                self.make_attempt(q, s, 2, start + timedelta(hours=26))
            if k == 'arif.hossain' and n == 1 and q.week < self.cw:   # an extra attempt granted (accommodation)
                self.add(AttemptGrant(quiz_id=q.id, user_id=s['u'].id, extra=1, granted_by=coord.id, granted_at=start + timedelta(days=1)))
                self.make_attempt(q, s, 2, start + timedelta(days=2))

    # ---------- reflections, documents, peer feedback ----------
    def reflections(self):
        coord = self.staff['coord'][0]
        tas = {g: u for u, g in self.staff.values() if g}
        ref = self.add(FormTemplate(course_id=self.course.id, kind='reflection', title='Weekly reflection',
                                    intro='Write about one idea from this week and how you used it. Four short answers; 10 minutes.',
                                    owner='individual', questions=C.REFLECTION_QUESTIONS, weeks=list(range(1, 13)), due_days=6, visibility='staff',
                                    graded=False, active=True, created_by=coord.id, created_at=self.at(1, -10)))
        charter = self.add(FormTemplate(course_id=self.course.id, kind='document', title='Team charter', intro='Agree how your team works.',
                                        owner='team', questions=[{'id': 'goal', 'label': 'Our goal', 'type': 'long', 'required': True},
                                                                 {'id': 'rules', 'label': 'How we work together', 'type': 'long', 'required': True}],
                                        weeks=None, due_at=self.due(2), visibility='team', graded=False, active=True, created_by=coord.id,
                                        created_at=self.at(1, -10)))
        self.db.flush()
        rng = self.rng
        for w in range(1, min(self.cw, 12) + 1):
            for s in self.students:
                k = s['key']
                if k == 'ava' or (s['late'] and w < self.cw - 1):
                    continue
                current = w == self.cw
                if current:
                    st = rng.random()
                    status = 'submitted' if st < .25 else 'draft' if st < .55 else None
                    if k in ('alex',):
                        status = 'draft'
                else:
                    status = 'submitted' if rng.random() < s['diligence'] and not (k == 'liam' and w in (2, 4, 5)) else ('draft' if rng.random() < .3 else None)
                if not status:
                    continue
                answers = {'learned': f'This week I learned {C.LEARNED[(w - 1) % len(C.LEARNED)]}.',
                           'applied': rng.choice(C.APPLIED) + '.', 'team': rng.choice(C.TEAMWORK), 'next': rng.choice(C.NEXT)}
                if status == 'draft':
                    answers = {'learned': answers['learned'], 'applied': answers['applied']}
                due = self.due(w)
                late = status == 'submitted' and not current and rng.random() < .1
                sub_at = (due + timedelta(hours=rng.randint(2, 30))) if late else due - timedelta(hours=rng.randint(4, 90))
                sub_at = min(sub_at, self.now - timedelta(hours=1))
                r = self.add(FormResponse(template_id=ref.id, course_id=self.course.id, week=w, owner_key=f'u:{s["u"].id}', user_id=s['u'].id,
                                          answers=answers, status=status, version=1, saved_at=sub_at, saved_by=s['u'].id,
                                          submitted_at=sub_at if status == 'submitted' else None, submitted_by=s['u'].id if status == 'submitted' else None))
                if status == 'submitted' and not current and w < self.cw - 1 and rng.random() < .45:
                    r.feedback, r.feedback_by, r.feedback_at = rng.choice(C.REFLECTION_FEEDBACK), tas[s['group']].id, sub_at + timedelta(days=2)
                    r.feedback_released = rng.random() < .85
        for team, members in self.plan.items():
            if self.cw < 2 or not any(self.team_of.get(k) == team for k in members):
                continue
            self.add(FormResponse(template_id=charter.id, course_id=self.course.id, week=0, owner_key=f't:{team}', team=team,
                                  answers={'goal': f'Deliver a usable {self.course.settings["projects"][team]}.', 'rules': 'Meet twice a week; reply within a day; review every pull request.'},
                                  status='submitted' if self.rng.random() < .85 else 'draft', version=1, saved_at=self.at(2, 3),
                                  submitted_at=self.at(2, 4)))

    def peer(self):
        coord = self.staff['coord'][0]
        forms = [('Early team check-in', 3, self.at(3, 0), self.at(4, 2, 23, 59)), ('Mid-semester peer feedback', 6, self.at(5, 4), self.at(6, 4, 23, 59)),
                 ('Final peer evaluation', 12, self.at(12, 0), self.at(12, 6, 23, 59))]
        prompts = [{'id': 'strength', 'label': 'One thing this teammate did well', 'required': True},
                   {'id': 'improve', 'label': 'One thing they could improve', 'required': False}]
        for title, week, opens, closes in forms:
            if week > self.cw + 1:
                continue
            f = self.add(PeerForm(course_id=self.course.id, kind='peer', title=title, intro='Rate each teammate and give one comment. Anonymous to them.',
                                  dimensions=C.PEER_DIMENSIONS, scale=5, prompts=prompts, anonymous=True, recipient_view='summary', opens_at=opens,
                                  closes_at=closes, week=week, released=closes < self.now - timedelta(days=2), active=True, created_by=coord.id,
                                  created_at=opens - timedelta(days=2)))
            self.db.flush()
            if opens > self.now:
                continue
            for team, members in self.plan.items():
                ms = [k for k in members if self.team_of.get(k) == team]
                for a in ms:
                    done = self.rng.random() < (.55 if closes > self.now else .85)
                    if a == 'liam':
                        done = False
                    for b in ms:
                        if a == b or not done:
                            continue
                        ua, ub = self.by[a]['u'], self.by[b]['u']
                        t = min(closes, self.now) - timedelta(hours=self.rng.randint(2, 60))
                        self.add(PeerResponse(form_id=f.id, course_id=self.course.id, from_user_id=ua.id, to_user_id=ub.id, to_key=f'u:{ub.id}',
                                              team=team, ratings={d['id']: self.rng.randint(3, 5) for d in C.PEER_DIMENSIONS},
                                              comments={'strength': self.rng.choice(C.PEER_COMMENTS)}, status='submitted', saved_at=t, submitted_at=t))

    # ---------- team workspace, invitations ----------
    def workspace(self):
        rng = self.rng
        for n, (team, members) in enumerate(self.plan.items(), start=1):
            ms = [self.by[k]['u'] for k in members if self.team_of.get(k) == team]
            if len(ms) < 2:
                continue
            busy = n % 5 != 0                                   # some teams are quieter than others
            used_titles = set()
            first = 2
            for w in range(first, self.cw):
                if not busy and w % 2:
                    continue
                st = self.at(w, 1 + (n % 3), 14)
                att = {str(u.id): ('present' if rng.random() < .85 else rng.choice(['apology', 'absent'])) for u in ms}
                outstanding = w == self.cw - 1 and n in (3, 7, 11)
                m = self.add(Meeting(course_id=self.course.id, team=team, title=f'{team}: {C.MEETING_TITLES[(w - 1) % len(C.MEETING_TITLES)]}',
                                     starts_at=st, duration_min=rng.choice([30, 45, 60]), mode=rng.choice(['online', 'in_person']),
                                     location='Room 3.12' if n % 2 else 'Online (team call)',
                                     agenda='1. Review last week\'s actions\n2. Plan this week\'s work\n3. Risks and questions',
                                     facilitator_id=ms[0].id, recorder_id=ms[-1].id, status='held', attendance=att,
                                     minutes={} if outstanding else {'summary': f'Reviewed progress on {self.course.settings["projects"][team]}.',
                                                                    'decisions': rng.choice(C.DECISIONS), 'issues': 'None blocking.',
                                                                    'next': f'Next meeting in week {w + 1}.'},
                                     minutes_status='none' if outstanding else 'submitted', created_by=ms[0].id, created_at=st - timedelta(days=2),
                                     updated_at=st + timedelta(hours=2)))
                self.db.flush()
                if w >= self.cw - 2:
                    for i, title in enumerate(rng.sample(C.TASKS, 2)):
                        if title in used_titles:              # 2.12.10: never two open tasks with one title in a team (same random draws)
                            title = next(t for t in C.TASKS if t not in used_titles)
                        used_titles.add(title)
                        due = st + timedelta(days=rng.randint(2, 9))
                        status = 'done' if due < self.now and rng.random() < .7 else rng.choice(['todo', 'in_progress', 'review'])
                        self.add(TeamTask(course_id=self.course.id, team=team, title=title, assignee_id=ms[(i + w) % len(ms)].id, due_at=due,
                                          status=status, meeting_id=m.id, created_by=ms[0].id, created_at=st, updated_at=st))
            if self.cw <= 12:
                nxt = self.at(self.cw, 4, 15) if busy else self.at(self.cw + 1, 1, 15)
                self.add(Meeting(course_id=self.course.id, team=team, title=f'{team}: Sprint review', starts_at=nxt, duration_min=45, mode='online',
                                 location='Online (team call)', agenda='1. Demo of the week\'s work\n2. Plan the next sprint', facilitator_id=ms[0].id,
                                 status='scheduled', attendance={}, minutes={}, minutes_status='none', created_by=ms[0].id,
                                 created_at=self.now - timedelta(days=1), updated_at=self.now - timedelta(days=1)))

    def invitations(self):
        if self.cw < 2:
            return
        u = lambda k: self.by[k]['u']                           # noqa: E731
        c = self.course.id
        team_members = lambda t: [k for k, v in self.team_of.items() if v == t]   # noqa: E731
        # accepted (history): Noah invited Alex into Team 02
        self.add(TeamInvite(course_id=c, team='Team 02', from_user_id=u('noah').id, to_user_id=u('alex').id, kind='invite', status='accepted',
                            created_at=self.at(1, 3, 11), answered_at=self.at(1, 3, 18), email_status='captured', message='Join Team 02?'))
        if self.cw <= 12:
            # pending: Noah invited Olivia (the main demo)
            inv = self.add(TeamInvite(course_id=c, team='Team 02', from_user_id=u('noah').id, to_user_id=u('olivia').id, kind='invite', status='pending',
                                      created_at=self.now - timedelta(hours=20), expires_at=self.now + timedelta(days=5), email_status='captured',
                                      message='Would you like to join Team 02? We are building the Smart Campus Navigation app.'))
            self.db.flush()
            self.mail(u('olivia'), 'Noah Williams via Orangebd LMS', 'Noah Williams invited you to join Team 02 in Software Engineering',
                      f'Hello Olivia,\n\nNoah Williams has invited you to join their project team in DEMO-SE301 · Software Engineering.\n\nTeam: Team 02 (2 of 4 places taken)\n'
                      f'Message from Noah:\nWould you like to join Team 02? We are building the Smart Campus Navigation app.\n\nReview the invitation: /invite/{inv.id}\n\n'
                      'Opening the link does not accept anything: you decide on the invitation page.', 'team_invite', self.now - timedelta(hours=20))
            self.add(Notification(course_id=c, user_id=u('olivia').id, kind='team_invite', key=f'invite:{inv.id}',
                                  text='Noah Williams invited you to join Team 02.', link=f'/invite/{inv.id}', created_at=self.now - timedelta(hours=20)))
            # multiple pending invitations to one student
            other = self.unplaced[4]
            for team in ('Team 04', 'Team 07'):
                frm = team_members(team)
                if frm:
                    i2 = self.add(TeamInvite(course_id=c, team=team, from_user_id=u(frm[0]).id, to_user_id=u(other).id, kind='invite', status='pending',
                                             created_at=self.now - timedelta(days=1, hours=self.rng.randint(1, 9)), expires_at=self.now + timedelta(days=4),
                                             email_status='captured'))
                    self.db.flush()
                    self.add(Notification(course_id=c, user_id=u(other).id, kind='team_invite', key=f'invite:{i2.id}',
                                          text=f'{u(frm[0]).full_name} invited you to join {team}.', link=f'/invite/{i2.id}', created_at=i2.created_at))
        # declined and expired (history)
        frm = team_members('Team 10')
        if frm:
            self.add(TeamInvite(course_id=c, team='Team 10', from_user_id=u(frm[0]).id, to_user_id=u('mia').id, kind='invite', status='declined',
                                created_at=self.now - timedelta(days=3), answered_at=self.now - timedelta(days=2), email_status='captured'))
        frm = team_members('Team 15')
        if frm:
            self.add(TeamInvite(course_id=c, team='Team 15', from_user_id=u(frm[0]).id, to_user_id=u('ava').id, kind='invite', status='expired',
                                created_at=self.at(1, 2), expires_at=self.at(2, 2), answered_at=self.at(2, 2), email_status='captured'))

    # ---------- communication ----------
    def communication(self):
        fac, coord = self.staff['faculty'][0], self.staff['coord'][0]
        tas = [u for u, g in self.staff.values() if g]
        for week, title, body in C.ANNOUNCEMENTS:
            if week <= self.cw:
                self.add(Announcement(course_id=self.course.id, title=title, body=body, target='all', active=True, created_by=coord.id,
                                      created_at=min(self.at(week, 0, 10), self.now - timedelta(hours=3))))
        for week, title, question, replies, answered in C.DISCUSSIONS:
            if week > self.cw:
                continue
            asker = self.students[(week * 7) % len(self.students)]['u']
            t0 = min(self.at(week, 2, 19), self.now - timedelta(hours=6))
            th = self.add(Thread(course_id=self.course.id, author_id=asker.id, kind='question', title=title, week=week, answered=answered,
                                 created_at=t0, last_post_at=t0))
            self.db.flush()
            self.add(Post(thread_id=th.id, author_id=asker.id, body=question, created_at=t0))
            for i, (who, text) in enumerate(replies):
                a = {'faculty': fac, 'ta': tas[i % 3]}.get(who) or self.students[(week * 11 + i) % len(self.students)]['u']
                t1 = min(t0 + timedelta(hours=3 * (i + 1)), self.now - timedelta(hours=1))
                self.add(Post(thread_id=th.id, author_id=a.id, body=text, created_at=t1))
                th.last_post_at = t1
        notes = [('emma', 'Excellent work on the requirements: your acceptance criteria are a model for the class.'),
                 ('liam', 'I noticed two missing submissions. Please book a consultation this week; we can plan how to catch up.'),
                 ('alex', 'Good progress on the architecture. Keep the decision records up to date as the design changes.')]
        for k, text in notes:
            if self.cw >= 4:
                self.add(Feedback(course_id=self.course.id, student_id=self.by[k]['u'].id, author_id=fac.id, week=self.cw - 1, text=text,
                                  created_at=self.now - timedelta(days=2), read_at=None if k != 'emma' else self.now - timedelta(days=1)))
        # notifications for staff and students (read and unread)
        c = self.course.id
        def note(user, kind, key, text, link, read=False, ago=6):
            self.add(Notification(course_id=c, user_id=user.id, kind=kind, key=key, text=text, link=link, created_at=self.now - timedelta(hours=ago),
                                  read_at=self.now - timedelta(hours=1) if read else None))
        if self.cw >= 2:
            for key in ('coord', 'faculty'):
                note(self.staff[key][0], 'notice', 'grading', 'New submissions are waiting: see Grading.', '/teacher/grading')
                note(self.staff[key][0], 'notice', 'teams', f'{len(self.unplaced)} students are not in a team yet.', '/teacher/teams', read=True)
                note(self.staff[key][0], 'notice', 'questions', 'A student question has no answer yet.', '/discussions?kind=question&open=1')
            for u, g in [(u, g) for u, g in self.staff.values() if g]:
                note(u, 'notice', 'tutorial', f'Submissions from {g} are ready for provisional marking.', '/teacher/grading')
            note(self.by['alex']['u'], 'form', f'form:week:{self.cw}', 'Your weekly reflection draft is not submitted yet.', '/reflections')
            note(self.by['emma']['u'], 'notice', 'feedback', 'Feedback on Assignment 01 is available.', '/student/feedback', read=True, ago=50)
        note(self.staff['admin'][0], 'notice', 'demo', 'The demonstration environment is ready (DEMO-SE301).', '/demo/admin')
        if self.cw >= 2:
            self.mail(self.by['emma']['u'], 'Orangebd LMS', 'Your feedback on Assignment 01 is available', 'Hello Emma,\n\nYour teacher released feedback on '
                      'Assignment 01: Requirements Analysis.\n\nView feedback: /student/feedback', 'results', self.now - timedelta(days=2))

    def mail(self, user, from_name, subject, text, template, when):
        self.add(DemoMail(demo_env_id=self.env.id, to_user_id=user.id, to_addr=user.email, from_name=from_name, subject=subject, text=text,
                          template=template, created_at=when))

    def tours(self):
        for s in self.students:
            if s['key'] in ('ava', 'mia'):
                continue
            self.add(TourProgress(user_id=s['u'].id, tour='student', version=1, step=10, status='completed', started_at=self.at(1, 0),
                                  updated_at=self.at(1, 0), completed_at=self.at(1, 0)))
        for key in ('coord', 'ta1', 'ta2'):
            self.add(TourProgress(user_id=self.staff[key][0].id, tour='faculty', version=1, step=11, status='completed', started_at=self.at(1, -7),
                                  updated_at=self.at(1, -7), completed_at=self.at(1, -7)))

    # ---------- 2.12.13: what the recording journeys show (own random generator: every row above is unchanged) ----------
    def journeys(self):
        self.jr = random.Random(f'demo-se301-journeys-v{C.DATASET_VERSION}-{self.stage}')
        s = dict(self.course.settings)
        s['course_ai'] = {'enabled': True, 'audience': 'all', 'features': {}}   # the one AI switch: Teachers and students
        self.course.settings = s
        self.rubrics()
        self.alex_work()
        self.practice()
        self.attendance()
        self.office_hours()
        self.materials()
        self.messages()
        self.team_thread()
        self.comment_bank()
        self.peer_open_for_alex()

    def peer_open_for_alex(self):
        """Alex fills the open peer-feedback form during the recording, so he has not answered it yet."""
        from sqlalchemy import delete
        open_ids = [f.id for f in self.db.scalars(select(PeerForm).where(PeerForm.course_id == self.course.id))
                    if f.opens_at <= self.now < f.closes_at]
        if open_ids:
            self.db.execute(delete(PeerResponse).where(PeerResponse.form_id.in_(open_ids), PeerResponse.from_user_id == self.by['alex']['u'].id))

    @staticmethod
    def rubric_of(rows, outcomes):
        nums = re.findall(r'LO(\d)', outcomes)
        if '-' in outcomes and len(nums) == 2:
            nums = [str(n) for n in range(int(nums[0]), int(nums[1]) + 1)]
        cos = [f'CO{n}' for n in nums]
        return {'criteria': [{'id': f'c{i + 1}', 'name': name, 'cos': cos, 'levels': [
            {'points': float(pts), 'label': 'Excellent', 'desc': desc},
            {'points': round(pts * .75, 2), 'label': 'Good', 'desc': 'Mostly meets it; one or two gaps.'},
            {'points': round(pts * .5, 2), 'label': 'Developing', 'desc': 'Meets it in part.'},
            {'points': 0.0, 'label': 'Missing', 'desc': 'Missing or not met.'}]} for i, (name, pts, desc) in enumerate(rows)]}

    def rubrics(self):
        for key, _t, _w, _wt, _mx, _team, outcomes, *_x, rows in C.ASSIGNMENTS:
            self.tasks[key].rubric_data = self.rubric_of(rows, outcomes)

    def mark(self, sub, picks, feedback, by, at):
        task = self.tasks_by_id[sub.task_id]
        rub = task.rubric_data
        raw, full, mark, _ = rubrics.score(rub, picks, task.max_points)
        sub.rubric_marks = {'rubric': rub, 'version': rubrics.version(rub), 'picks': picks, 'raw': raw, 'max': full}
        sub.grade, sub.feedback, sub.graded_by, sub.graded_at = mark, feedback, by.id, at
        sub.prov_grade = sub.prov_feedback = sub.prov_by = sub.prov_at = None

    def own_submission(self, key, text, when):
        t, alex = self.tasks[key], self.by['alex']['u']
        sub = self.db.scalar(select(Submission).where(Submission.task_id == t.id, Submission.user_id == alex.id))
        if sub is None:
            sub = self.add(Submission(task_id=t.id, user_id=alex.id, text=text, submitted_at=when, is_late=False))
            self.db.flush()
        return sub

    def alex_work(self):
        """Alex: Assignment 01 marked with the structured rubric and feedback; Assignment 02 returned for revision."""
        coord, alex = self.staff['coord'][0], self.by['alex']['u']
        self.tasks_by_id = {t.id: t for t in self.tasks.values()}
        a1, a2 = self.tasks['a1'], self.tasks['a2']
        if a1.week < self.cw - 1:
            sub = self.own_submission('a1', 'Requirements specification for Smart Campus Navigation: 9 user stories with acceptance criteria, '
                                            '4 non-functional requirements and the assumptions we made.', a1.due_at - timedelta(hours=20))
            self.mark(sub, {'c1': 0, 'c2': 1, 'c3': 0, 'c4': 1},
                      'Strong user stories: each has a clear role, goal and benefit. Two acceptance criteria are not yet measurable '
                      '("loads quickly"): give a number and the conditions. The non-functional requirements are well chosen.',
                      coord, a1.due_at + timedelta(days=4))
        if a2.week < self.cw:
            sub = self.own_submission('a2', 'Architecture summary for Smart Campus Navigation: layered web application, component diagram, '
                                            'ADR-1 map provider, ADR-2 offline cache.', a2.due_at - timedelta(hours=30))
            sub.version, sub.revision_state = sub.version or 1, None
            self.mark(sub, {'c1': 1, 'c2': 2, 'c3': 2, 'c4': 1},
                      'The component diagram is clear. The decisions are listed but not argued: for each ADR give the options you '
                      'considered and why you chose one.', coord, self.now - timedelta(days=2))
            self.db.flush()
            due = datetime.combine((self.now + timedelta(days=5)).astimezone(TZ).date(), time(23, 59), tzinfo=TZ)
            v = logic.return_for_revision(self.db, coord, sub, 'Please add the options you considered and the reasons to ADR-1 and ADR-2, '
                                                               'then submit again. Your diagram does not need to change.', due)
            v.returned_at = self.now - timedelta(days=1, hours=20)
            self.add(Notification(course_id=self.course.id, user_id=alex.id, kind='notice', key=f'revision:{sub.id}',
                                  text='Assignment 02 was returned for revision: see the note and your new due date.',
                                  link=f'/student/task/{a2.id}', created_at=v.returned_at))

    def practice(self):
        week, title, questions = C.PRACTICE
        if week > self.cw:
            return
        content = {'format': 2, 'week': week, 'kind': 'practice', 'set': 1, 'title': title, 'questions': questions}
        errors, _ = quizfmt.validate(content, 'practice')
        assert not errors, (title, errors)
        q = self.add(Quiz(course_id=self.course.id, source='portal', key='demo/practice-06', week=week, kind='practice', set_no=1, title=title,
                          content=content, content_hash=hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest(),
                          source_path='demo', present=True, locked=False, opens_at=self.at(week, 0, 8), closes_at=None, max_attempts=20,
                          show_results='immediate', results_released=True, release_level='full', synced_at=self.at(1, -14),
                          updated_at=self.at(week, 0, 8)))
        self.db.flush()
        right = {'p1': 0, 'p2': 0, 'p3': False, 'p4': [0, 1, 3], 'p5': 0}
        alex = self.by['alex']
        self.make_attempt(q, alex, 1, self.now - timedelta(hours=26), resp=dict(right, p2=2, p4=[0, 1]))   # one wrong, one partly right
        for st in self.jr.sample([x for x in self.students if x['key'] not in ('alex', 'ava')], 14):
            self.make_attempt(q, st, 1, self.now - timedelta(hours=self.jr.randint(5, 60)))

    def attendance(self):
        coord, marks = self.staff['coord'][0], {}
        for w in range(1, min(self.cw, 13)):
            st = self.at(w, 0, 10)
            sess = self.add(ClassSession(course_id=self.course.id, starts_at=st, title=f'Lecture, week {w}', code=None, taken=True,
                                         created_by=coord.id, created_at=st))
            self.db.flush()
            for s in self.students:
                if s['joined'] > st:
                    continue
                r = self.jr.random()
                miss = .25 if s['key'] == 'liam' else .06
                status = 'absent' if r < miss else 'late' if r < miss + .07 else 'present'
                if s['key'] == 'alex':
                    status = 'late' if w == 3 else 'present'
                if s['key'] == 'ava':
                    status = 'absent'
                marks[(sess.id, s['u'].id)] = self.add(AttendanceMark(session_id=sess.id, student_id=s['u'].id, status=status,
                                                                      source='code' if status != 'absent' and r > .5 else 'teacher',
                                                                      marked_by=coord.id, marked_at=st + timedelta(minutes=12)))

    def office_hours(self):
        coord, ta1 = self.staff['coord'][0], self.staff['ta1'][0]
        base = (self.now + timedelta(days=1)).astimezone(TZ).date()
        slots = []
        for i in range(4):
            slots.append(self.add(OfficeSlot(course_id=self.course.id, staff_id=coord.id, starts_at=datetime.combine(base, time(10, 15 * i), tzinfo=TZ),
                                             minutes=15, mode='in_person', place='Room 3.12', capacity=1, note='Questions on the project or the assignments.',
                                             created_at=self.now - timedelta(days=2))))
        d2 = base + timedelta(days=1)
        for i in range(3):
            slots.append(self.add(OfficeSlot(course_id=self.course.id, staff_id=ta1.id, starts_at=datetime.combine(d2, time(14, 20 * i), tzinfo=TZ),
                                             minutes=20, mode='online', place='https://meet.demo.example/ta01', capacity=2,
                                             note='Tutorial A: help with Assignment 02.', created_at=self.now - timedelta(days=1))))
        self.db.flush()
        self.add(OfficeBooking(slot_id=slots[1].id, student_id=self.by['emma']['u'].id, note='Feedback on our test plan idea.',
                               created_at=self.now - timedelta(hours=20)))
        self.add(OfficeBooking(slot_id=slots[4].id, student_id=self.by['liam']['u'].id, note='How to catch up on the missing work.',
                               created_at=self.now - timedelta(hours=8)))

    PDF = (b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n'
           b'3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>endobj\n'
           b'4 0 obj<</Length 88>>stream\nBT /F1 24 Tf 72 760 Td (Week 6: Software design) Tj 0 -40 Td /F1 14 Tf (Lecture slides, DEMO-SE301) Tj ET\n'
           b'endstream endobj\n5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n')

    def materials(self):
        coord, week = self.staff['coord'][0], min(self.cw, 12)
        try:
            rel, sha = resources.store(self.course.id, 'week-slides.pdf', self.PDF)
        except OSError:
            rel, sha = None, None
        if rel:
            self.add(CourseResource(course_id=self.course.id, week=week, kind='file', title=f'Week {week} lecture slides',
                                    original_name=f'week-{week:02d}-slides.pdf', stored_name=rel, size=len(self.PDF), sha256=sha, required=True,
                                    position=1, created_by=coord.id, created_at=self.at(week, 0, 8)))
        self.add(CourseResource(course_id=self.course.id, week=week, kind='link', title='The C4 model for visualising software architecture',
                                url='https://c4model.com/', required=False, position=2, created_by=coord.id, created_at=self.at(week, 0, 8)))

    def messages(self):
        coord = self.staff['coord'][0]
        alex, liam = self.by['alex']['u'], self.by['liam']['u']
        t0 = self.now - timedelta(days=3, hours=4)
        c1 = self.add(Conversation(course_id=self.course.id, student_id=alex.id, subject='Contribution statement for Assignment 02',
                                   about_kind='task', about_id=self.tasks['a2'].id, about_label=self.tasks['a2'].title, state='answered',
                                   started_by=alex.id, created_at=t0, last_at=t0 + timedelta(hours=5), waiting_since=None))
        self.db.flush()
        self.add(ConversationMessage(conversation_id=c1.id, author_id=alex.id, created_at=t0, seen_at=t0 + timedelta(hours=4),
                                     body='Should each of us write our own contribution statement, or one for the team?'))
        self.add(ConversationMessage(conversation_id=c1.id, author_id=coord.id, created_at=t0 + timedelta(hours=5), seen_at=t0 + timedelta(hours=7),
                                     body='One per person, a short paragraph: what you did and what you reviewed. Put it at the end of the team document.'))
        t1 = self.now - timedelta(hours=20)
        c2 = self.add(Conversation(course_id=self.course.id, student_id=liam.id, subject='Can I still submit Assignment 02?',
                                   about_kind='task', about_id=self.tasks['a2'].id, about_label=self.tasks['a2'].title, state='open',
                                   started_by=liam.id, created_at=t1, last_at=t1, waiting_since=t1))
        self.db.flush()
        self.add(ConversationMessage(conversation_id=c2.id, author_id=liam.id, created_at=t1,
                                     body='I was ill last week and missed the deadline for Assignment 02. Can I still submit it this week?'))

    def team_thread(self):
        team = self.team_of.get('alex')
        if not team or self.cw < 3:
            return
        noah, alex = self.by['noah']['u'], self.by['alex']['u']
        t0 = self.now - timedelta(days=1, hours=6)
        th = self.add(Thread(course_id=self.course.id, author_id=noah.id, kind='discussion', title='Who presents the demo on Friday?',
                             week=self.cw, team=team, created_at=t0, last_post_at=t0 + timedelta(hours=2)))
        self.db.flush()
        self.add(Post(thread_id=th.id, author_id=noah.id, body='Only our team sees this thread. Who wants to present the demo at the sprint review?',
                      created_at=t0))
        self.add(Post(thread_id=th.id, author_id=alex.id, body='I can do it; I will prepare the route-search part tonight.',
                      created_at=t0 + timedelta(hours=2)))

    def comment_bank(self):
        texts = ['Clear structure: headings and short paragraphs make this easy to follow.',
                 'Make the acceptance criteria measurable: give a number and the conditions.',
                 'For each decision, say which options you considered and why you chose this one.',
                 'Good use of evidence; link each claim to its source.']
        for key in ('coord', 'ta1'):
            for i, t in enumerate(texts):
                self.add(BankComment(user_id=self.staff[key][0].id, text=t, used=3 - i if i < 3 else 0, created_at=self.at(1, -7)))

    def run(self):
        self.people()
        self.teams()
        self.assignments()
        self.quizzes()
        self.reflections()
        self.peer()
        self.workspace()
        self.invitations()
        self.communication()
        self.tours()
        self.db.flush()
        self.journeys()
        self.db.flush()
        return self.course
