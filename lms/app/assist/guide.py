"""2.9: the guiding assistant behind the floating widget. One ask box: this module decides, per question, whether the LMS's own
records answer it (built-in, instant, free) or the user's own free AI phrases an answer from course material, and puts the
answer cache in front of both. Default language: Bangla with English key terms, numbers and titles (Bangladeshi academic usage).

Order of decision (first match wins):
  quiz lock -> email/notification settings -> page navigation -> my stats/progress -> my tasks (deadlines, today, team, marks)
  -> course material (AI if connected and allowed, else the matching excerpts) -> anything else (AI if connected, else guidance)
"""
import json
import re

from . import answers as A, engine as E, gateway as G, knowledge as K, prompts as P, qcache as Q

# ---------------------------------------------------------------- navigation (real pages only, per role group)
NAV = {
    'student': [
        ('Home', 'হোম: আপনার কাজ ও Quiz', '/student', 'home হোম dashboard শুরু quiz quizzes কুইজ'),
        ('My progress', 'আপনার Marks, Feedback ও অগ্রগতি', '/student/progress', 'progress marks mark grade grades result results score feedback নম্বর ফলাফল অগ্রগতি রেজাল্ট'),
        ('Assignments', 'Assignment ও Gate জমা দিন', '/student/tasks', 'assignment assignments gate gates submit submission জমা এসাইনমেন্ট'),
        ('Team', 'আপনার Team, Invitation ও Meeting', '/student/team', 'team teams টিম দল invitation invite meeting মিটিং charter'),
        ('Materials', 'প্রতি Week-এর Learning materials', '/materials', 'material materials week weeks lecture slides reading পড়া সপ্তাহ উইক'),
        ('Reflections', 'Weekly reflection ও AI usage log', '/reflections', 'reflection reflections log ai usage রিফ্লেকশন'),
        ('Feedback', 'Peer feedback দিন', '/feedback', 'peer feedback evaluation মূল্যায়ন'),
        ('Course info', 'Course-এর বিবরণ, Outcome ও Policy', '/student/course', 'course info syllabus outcomes policy policies reading list কোর্স সিলেবাস নীতি'),
        ('Timeline', 'আপনার Timeline ও Notification', '/timeline', 'timeline notification notifications নোটিফিকেশন'),
        ('Discussions', 'প্রশ্ন ও আলোচনা', '/discussions', 'discussion discussions question forum আলোচনা প্রশ্ন'),
    ],
    'staff': [
        ('Dashboard', 'Teacher dashboard ও Start here', '/teacher', 'dashboard home হোম start'),
        ('Grading', 'Grading-এর অপেক্ষায় থাকা কাজ', '/teacher/grading', 'grading grade mark marking নম্বর মার্ক'),
        ('Assignments', 'Assignment ও Gate', '/teacher/tasks', 'assignment assignments gate gates task'),
        ('Quizzes', 'Quiz lock/unlock ও Result', '/teacher/quizzes', 'quiz quizzes কুইজ unlock lock'),
        ('Students', 'Student list', '/teacher/students', 'student students ছাত্র শিক্ষার্থী'),
        ('Teams', 'Team matrix ও Team rules', '/teacher/teams', 'team teams টিম দল'),
        ('Reflections and feedback', 'Reflection-এ Feedback দিন', '/teacher/forms', 'reflection reflections feedback রিফ্লেকশন'),
        ('Announcements', 'Announcement লিখুন বা Publish করুন', '/teacher/announcements', 'announcement announcements ঘোষণা notice'),
        ('Analytics', 'Course ও Student analytics', '/teacher/analysis', 'analytics analysis report statistics পরিসংখ্যান'),
        ('Course setup', 'Course info, Weights ও Settings', '/teacher/course', 'course setup settings weights insights সেটআপ'),
        ('Materials', 'Learning materials', '/materials', 'material materials week weeks'),
    ],
    'admin': [
        ('Admin home', 'Admin home', '/admin', 'admin home'),
        ('People', 'People: Account, Role, Password reset', '/admin/people', 'people user users account password reset role'),
        ('Terms', 'Term dates (Deadline চালু করতে)', '/admin/terms', 'term terms date dates semester সেমিস্টার তারিখ'),
        ('Notify', 'Email notice পাঠান', '/admin/notify', 'notify notice email send নোটিশ ইমেইল পাঠাও'),
        ('Courses', 'Course তালিকা', '/admin/courses', 'courses course'),
        ('Audit log', 'Audit log', '/admin/audit', 'audit log history'),
        ('Live grid', 'System-এর Live অবস্থা', '/admin/system/grid', 'live grid system status server'),
        ('Demo Centre', 'Demo course', '/admin/demo', 'demo'),
    ],
}
COMMON = [('Email notifications', 'কোন Email পাবেন তা বেছে নিন', '/account/email', 'email ইমেইল notification notifications নোটিফিকেশন'),
          ('Password', 'Password বদলান', '/account/password', 'password পাসওয়ার্ড'),
          ('My AI assistant', 'নিজের free AI যুক্ত করুন', '/assistant/settings', 'ai settings connect openrouter')]

PAGES = [   # where the user is now (longest prefix wins), in Bangla with English key terms
    ('/student/progress', 'My progress'), ('/student/tasks', 'Assignments'), ('/student/team', 'Team'), ('/student/course', 'Course info'),
    ('/student/quiz', 'Quiz'), ('/student/attempt', 'Quiz attempt'), ('/student/week', 'Week'), ('/student', 'Home'),
    ('/teacher/grading', 'Grading'), ('/teacher/tasks', 'Assignments'), ('/teacher/task', 'Assignment'), ('/teacher/quizzes', 'Quizzes'),
    ('/teacher/students', 'Students'), ('/teacher/teams', 'Teams'), ('/teacher/forms', 'Reflections and feedback'),
    ('/teacher/announcements', 'Announcements'), ('/teacher/analysis', 'Analytics'), ('/teacher/course', 'Course setup'), ('/teacher', 'Dashboard'),
    ('/admin/people', 'People'), ('/admin/terms', 'Terms'), ('/admin/notify', 'Notify'), ('/admin', 'Admin'),
    ('/materials', 'Materials'), ('/reflections', 'Reflections'), ('/forms', 'Reflection'), ('/feedback', 'Peer feedback'),
    ('/discussions', 'Discussions'), ('/timeline', 'Timeline'), ('/account', 'Account'), ('/assistant', 'Assistant')]

TASK_INTENTS = ('next', 'today', 'week', 'overdue', 'workload')
RX = {
    'email': r'\b(e-?mail|notifications?|notify|subscribe|unsubscribe|alerts?)\b|ইমেইল|ই-মেইল|নোটিফিকেশন|নোটিফাই|জানাবে|জানিও',
    'nav': r'\b(where|open|go to|goto|link|page|find|navigate|take me|show me)\b|কোথায়|কোথায়|কোথা|যাব|যাবো|খুলব|খুলবো|লিংক|লিঙ্ক|পেজ|পাতা|খুঁজে|কোন পাতায়',
    'stats': r'\b(progress|stats?|statistics|overview|how am i doing|summary|status)\b|অগ্রগতি|কেমন করছি|সারাংশ|অবস্থা|পরিসংখ্যান',
    'todo': r'\b(to ?do|what should i do|action|pending|required|next)\b|করণীয়|করণীয়|কি করব|কী করব|কী করতে হবে|বাকি কাজ|আগে কোনটা',
}


def group_of(role):
    return 'student' if role == 'STUDENT' else 'staff'


def nav_items(role, is_admin):
    items = list(NAV[group_of(role)]) + (NAV['admin'] if is_admin else []) + COMMON
    return [{'title': t, 'bn': bn, 'url': u} for t, bn, u, _ in items]


def page_label(path):
    best = ''
    for prefix, label in PAGES:
        if (path or '').startswith(prefix) and len(prefix) > len(best):
            best, lab = prefix, label
    return lab if best else 'LMS'


def _match_nav(q, role, is_admin, k=3):
    ws = Q.words(q)
    scored = []
    for t, bn, u, kw in list(NAV[group_of(role)]) + (NAV['admin'] if is_admin else []) + COMMON:
        keys = set(kw.lower().split()) | set(t.lower().split())
        s = len(ws & keys)
        if s:
            scored.append((s, t, bn, u))
    scored.sort(key=lambda x: -x[0])
    return scored[:k]


# ---------------------------------------------------------------- the panel: stats, chart and what to do now
def panel(db, user, role, course_id, path, is_admin):
    from ..models import Course
    c = db.get(Course, course_id) if course_id else None
    out = {'role': role, 'page': page_label(path), 'course': {'code': c.code, 'title': c.title} if c else None,
           'name': (user.full_name or user.username).split()[0], 'quiz_active': G.quiz_active(db, user)}
    if role == 'STUDENT':
        s = E.student_summary(db, user)
        f = s['facts']
        wl = s['workload']
        out['stats'] = [{'label': 'Pending', 'bn': 'বাকি কাজ', 'value': f['pendingTasks']},
                        {'label': 'Overdue', 'bn': 'Deadline পেরিয়েছে', 'value': f['overdueTasks'], 'warn': bool(f['overdueTasks'])},
                        {'label': 'Unread feedback', 'bn': 'না-পড়া Feedback', 'value': f['unreadFeedback']}]
        out['chart'] = {'title': 'এই সপ্তাহের কাজ (hours, আনুমানিক)', 'bars': [
            {'label': 'Today', 'value': round(wl['today'][1] / 60, 1)}, {'label': 'This week', 'value': round(wl['week'][1] / 60, 1)}]}
        out['todos'] = [{'text': x['title'], 'meta': (f'Deadline {E._fmt(x["due"])}' if x['due'] else x['priority'].title()),
                         'url': x['url'], 'level': x['priority']} for x in s['tasks'][:4]]
        out['headline'] = (f'আপনার {f["pendingTasks"]}টি কাজ বাকি' + (f', {f["overdueTasks"]}টির Deadline পেরিয়েছে' if f['overdueTasks'] else '') + '।'
                           if f['pendingTasks'] else 'এখন আপনার কোনো কাজ বাকি নেই। দারুণ!')
        out['headline_en'] = (f'You have {f["pendingTasks"]} item{"s" if f["pendingTasks"] != 1 else ""} to do'
                              + (f', {f["overdueTasks"]} overdue' if f['overdueTasks'] else '') + '.' if f['pendingTasks'] else 'Nothing is waiting for you right now.')
    elif role in ('FACULTY', 'TEACHING_ASSISTANT') and course_id:
        s = E.staff_summary(db, user, course_id)
        lv = {'HIGH': 0, 'MEDIUM': 0, 'LOW': 0}
        for p, _, _ in s['items']:
            lv[p] = lv.get(p, 0) + 1
        out['stats'] = [{'label': 'Urgent', 'bn': 'জরুরি', 'value': lv['HIGH'], 'warn': bool(lv['HIGH'])},
                        {'label': 'This week', 'bn': 'এই সপ্তাহে', 'value': lv['MEDIUM']}, {'label': 'Later', 'bn': 'পরে', 'value': lv['LOW']}]
        out['chart'] = {'title': 'আপনার করণীয় (priority অনুযায়ী)', 'bars': [{'label': 'Urgent', 'value': lv['HIGH']},
                                                                          {'label': 'This week', 'value': lv['MEDIUM']}, {'label': 'Later', 'value': lv['LOW']}]}
        out['todos'] = [{'text': t, 'meta': p.title(), 'url': u, 'level': p} for p, t, u in s['items'][:4]]
        out['headline'] = f'আজ আপনার {len(s["items"])}টি করণীয় আছে।' if s['items'] else 'এই Course-এ এখন কোনো করণীয় নেই।'
        out['headline_en'] = (f'{len(s["items"])} item{"s" if len(s["items"]) != 1 else ""} need{"" if len(s["items"]) != 1 else "s"} your attention today.'
                              if s['items'] else 'Nothing needs your attention in this course right now.')
    else:
        s = E.admin_summary(db)
        out['stats'] = [{'label': k, 'bn': bn, 'value': s['facts'].get(k2, 0)} for k, bn, k2 in
                        (('Courses', 'চালু Course', 'activeCourses'), ('No faculty', 'Faculty নেই', 'coursesWithoutFaculty'),
                         ('Terms', 'তারিখ ছাড়া Term', 'termsIncomplete'))]
        out['chart'] = None
        out['todos'] = [{'text': t, 'meta': p.title(), 'url': u, 'level': p} for p, t, u in s['items'][:4]]
        out['headline'] = f'Admin: {len(s["items"])}টি বিষয়ে নজর দিন।' if s['items'] else 'Admin: সব ঠিক আছে।'
        out['headline_en'] = f'Admin: {len(s["items"])} item{"s" if len(s["items"]) != 1 else ""} to look at.' if s['items'] else 'Admin: all is well.'
    if is_admin:
        cs = Q.stats()
        n = cs.get('hits', 0) + cs.get('near_hits', 0) + cs.get('waited', 0)
        out['cache'] = {'served': n, 'misses': cs.get('misses', 0), 'ai_calls': cs.get('ai_calls', 0),
                        'rate': round(100 * n / max(1, n + cs.get('misses', 0)))}
    out['nav'] = nav_items(role, is_admin)
    out['email'] = {'address': user.email, 'verified': bool(user.email_verified), 'prefs': _prefs(user)}
    return out


def _prefs(user):
    from .. import prefs as P                                   # 2.11.4: the same choices as My notifications
    return [{'id': k, 'label': v, 'bn': bn, 'mode': P.mode(user, k)} for k, v, bn in P.CATS]


# ---------------------------------------------------------------- answering
def _content_version(db, course_id):
    from ..models import Course
    c = db.get(Course, course_id) if course_id else None
    s = (c.settings or {}) if c else {}
    return E.data_version({'wc': s.get('week_content'), 'ins': s.get('insights'), 'weeks': s.get('weeks')})


def _reply(text, source, links=(), card=None, chart=None, cached=None):
    return {'text': text, 'source': source, 'links': [{'title': t, 'url': u} for t, u in links if isinstance(u, str) and u.startswith('/')],
            'card': card, 'chart': chart, 'cached': cached}


def answer(db, user, q, role, course_id, path, is_admin, lang='bn'):
    q = ' '.join((q or '').split())[:1000]
    bn = lang == 'bn'
    if not q:
        return _reply('কিছু লিখে জিজ্ঞেস করুন।' if bn else 'Type a question.', 'builtin')
    if G.quiz_active(db, user):
        return _reply('আপনার একটি Graded Quiz চলছে: Submit না করা পর্যন্ত Assistant বিরতিতে আছে। Technical সমস্যা হলে Teacher-কে জানান।' if bn else
                      'You have a graded quiz open: the assistant is paused until you submit it.', 'blocked')
    s = q.lower()
    # 2.15.3: a question about course content ("How does notify work in the observer pattern?") skips the shortcuts below
    content = A.is_content(q)
    mine = bool(re.search(r'\b(my|me|i)\b|আমার|আমাকে|আমি|চালু|বন্ধ|\b(turn (on|off)|enable|disable|stop|settings?)\b', s))
    # 1. email and notification settings: a card in the chat
    if re.search(RX['email'], s) and (mine or not content):
        return _reply('আপনার Email notification এখানেই ঠিক করুন: কোন ধরনের Email পাবেন তা বেছে নিন। Account ও Urgent Email সবসময় আসে।' if bn else
                      'Choose here which emails you get. Account and Urgent emails always arrive.', 'builtin', [('Email notifications', '/account/email')],
                      card='email')
    # 2. my numbers: a small chart
    if re.search(RX['stats'], s) and (mine or not content):
        p = panel(db, user, role, course_id, path, is_admin)
        return _reply(p['headline'] if bn else p['headline_en'], 'builtin', [(x['text'][:60], x['url']) for x in p['todos'][:3]], chart=p.get('chart'))
    # 3. go to a page: shared by everyone with the same role group (cached)
    hits = _match_nav(q, role, is_admin)
    # 2.15.2: a short question about one's own work ("What is due this week?") is not a request for the Materials page
    if hits and (re.search(RX['nav'], s) or (not content and len(Q.words(q)) <= 3 and not re.search(RX['todo'], s) and A.intent(q) not in TASK_INTENTS)):
        scope = Q.scope_key('nav', course_id, group_of(role), is_admin, lang)          # 2.12.14 (S2): the course is in every scope
        got, how = Q.lookup(scope, q, exact=True)
        if got:
            return dict(got, cached=how, scope=scope)
        text = ('এই পাতাগুলো দেখুন:' if bn else 'These pages:') + ''.join(f'\n• {t}: {b}' for _, t, b, _ in hits)
        r = _reply(text, 'builtin', [(t, u) for _, t, _, u in hits])
        Q.store(scope, q, r, 'shared', exact=True)
        return dict(r, scope=scope)
    # 4. my tasks: the LMS's own records (personal; never shared)
    if role == 'STUDENT':
        built = A.answer(db, user, q, 'bn' if bn else 'en')
        if built:
            return _reply(built[0], 'builtin', built[1])
    elif not content and (re.search(RX['todo'], s) or A.intent(q) in ('next', 'today', 'week')):
        p = panel(db, user, role, course_id, path, is_admin)
        return _reply((p['headline'] if bn else p['headline_en']) + ''.join(f'\n• {x["text"]}' for x in p['todos']), 'builtin', [(x['text'][:60], x['url']) for x in p['todos']])
    if re.search(RX['todo'], s) and not content:
        p = panel(db, user, role, course_id, path, is_admin)
        return _reply(p['headline'] if bn else p['headline_en'], 'builtin', [(x['text'][:60], x['url']) for x in p['todos']])
    # 5. course material: one answer per course, role group, language and content version, shared by everyone (no personal data)
    excerpts = K.search(db, course_id, q) if course_id else []
    ai_ok = G.ready(db, user, 'chat')[0] and G.course_policy(db, course_id, 'chat')
    # 2.12.14 (S2): an answer an AI wrote is kept for its asker only (a question can carry instructions the model follows);
    # only the LMS's own excerpt list is shared, and only for exactly the same question.
    if excerpts:
        version = _content_version(db, course_id)
        if ai_ok:
            uscope = Q.scope_key('kbu', user.id, course_id, lang, version, P.VERSION)      # 2.15.3: a new prompt drops old answers

            def compute_ai():
                r = _ai(db, user, q, role, course_id, excerpts, lang)
                if r is not None:
                    Q.store(uscope, q, r, 'user', exact=True)
                return r
            r, how = Q.single_flight(uscope, q, compute_ai, exact=True)
            if r is not None:
                return dict(r, cached=how, scope=uscope)
        scope = Q.scope_key('kb', course_id, group_of(role), lang, version, 'builtin')

        def compute():
            r = _reply(('Course material-এ এগুলো পেলাম:' if bn else 'I found this in your course material:')
                       + ''.join(f'\n• {e["title"]}' for e in excerpts), 'builtin', [(e['title'], e['url']) for e in excerpts])
            Q.store(scope, q, r, 'shared', exact=True)
            return r
        r, how = Q.single_flight(scope, q, compute, exact=True)
        return dict(r, cached=how, scope=scope)
    # 6. anything else: the user's own AI if connected (cached per language), else guidance
    if ai_ok:
        scope = Q.scope_key('general', user.id, course_id, lang, P.VERSION)            # 2.12.14 (S2): per user, per course

        def compute():
            r = _ai(db, user, q, role, course_id, [], lang)
            if r is not None:
                Q.store(scope, q, r, 'user', exact=True)
            return r
        r, how = Q.single_flight(scope, q, compute, exact=True)
        if r is not None:
            return dict(r, cached=how, scope=scope)
    if ai_ok:      # 2.15.3: the model was asked but gave no usable answer: say so, not "the LMS cannot answer"
        return _reply(('আপনার AI এবার উত্তর দিতে পারেনি। প্রশ্নটা একটু অন্যভাবে লিখে আবার জিজ্ঞেস করুন, অথবা Teacher-কে জিজ্ঞেস করুন।' if bn else
                       'Your AI could not answer this time. Ask again in other words, or ask your teacher.'), 'builtin')
    return _reply(('এটা আমি LMS-এর তথ্য থেকে উত্তর দিতে পারছি না। নিচের কোনোটা চেষ্টা করুন, অথবা Teacher-কে জিজ্ঞেস করুন।' if bn else
                   'I cannot answer that from the LMS. Try one of these, or ask your teacher.'), 'builtin',
                  [(x['title'], x['url']) for x in nav_items(role, is_admin)[:3]])


def _ai(db, user, q, role, course_id, excerpts, lang):
    """The user's own free AI (orchestrator, $0), given only the question and published excerpts. None when it cannot answer."""
    ctx_ = {'question': q, 'sources': [{k: v for k, v in e.items() if k != 'url'} for e in excerpts]}
    r = G.run(db, user, 'chat', course_id, role, ctx_, ids=[e['id'] for e in excerpts], request=q, use_cache=False, language=lang)
    Q._count('ai_calls')
    if not r.get('ok'):
        return None
    text = r['data']['answer'] + (('\n(নিশ্চিত নই: Course page দেখুন বা Teacher-কে জিজ্ঞেস করুন।' if lang == 'bn' else
                                    '\n(Not sure: check the course page or ask your teacher.)') if r['data'].get('uncertain') else '')
    return dict(_reply(text, 'ai', [(e['title'], e['url']) for e in excerpts if e['id'] in (r['data'].get('sourceIds') or [])]),
                model=r.get('model'))


def suggestions(role, lang='bn'):
    if role == 'STUDENT':
        return ['আমার এই সপ্তাহের Deadline কী কী?', 'আগে কোনটা করব?', 'আমার Team page কোথায়?', 'আমার অগ্রগতি দেখাও', 'Email notification চালু করব কীভাবে?']
    if role in ('FACULTY', 'TEACHING_ASSISTANT'):
        return ['আজ আমার করণীয় কী?', 'Grading page কোথায়?', 'Course-এর অবস্থা দেখাও', 'Announcement কোথায় লিখব?', 'Email notification ঠিক করব']
    return ['Admin-এ কী নজর দেওয়া দরকার?', 'Term dates কোথায় সেট করব?', 'Notify page খুলো', 'System-এর অবস্থা দেখাও']


def to_json(x):
    return json.loads(json.dumps(x, default=str, ensure_ascii=False))
