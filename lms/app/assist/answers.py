"""Built-in answers (Layer 1) for the assistant chat: common questions answered from the engine's facts, in English or Bengali,
with links. Used when no AI is connected, when AI is not allowed, and to ground any AI answer."""
import re

from . import engine as E

INTENTS = [
    ('workload', r'\b(how much time|workload|hours|time should|allocate)\b|কত সময়'),
    ('next', r'\b(next|first|priority|highest|start with|most important)\b|কোনটা আগে|প্রথমে'),
    ('today', r'\b(today|tonight|due today)\b|আজ'),
    # 2.15.2: "week" alone is not a deadline question ("What does the Week 6 lecture say ...?" is about course material)
    ('week', r'\b(this week|due|deadline|assignments?|submit)\b|এই সপ্তাহ|জমা|assignment'),
    ('workload', r'\b(how much time|workload|hours|time should|allocate)\b|সময়'),
    ('overdue', r'\b(missed|overdue|late|behind)\b|বাকি পড়ে|মিস'),
    ('team', r'\b(team|meeting|invitation|invite|action items?)\b|টিম|মিটিং'),
    ('feedback', r'\b(feedback|grade|mark|marks|score)\b|ফিডব্যাক|নম্বর'),
]


# 2.15.3: built-in answers catch only clear questions about one's own deadlines and to-dos. A question that asks about course
# content ("What does the C4 model show for our first assignment?", "Suggest discussion questions for next week") goes to the
# model, even when it contains a word such as first, next, team or assignment.
TASK_CUE = (r"\b(due|deadlines?|overdue|to ?do|pending|what should i (do|work on|start)|what do i (do|need to do)|needs? my attention|"
            r"(my|our) (tasks?|deadlines?|work|assignments?|to ?do|priorit(y|ies)|workload|marks?|grades?|feedback)|"
            r"(my|our) team'?s? (action|meetings?|invitations?|tasks?)|action items?|my (meetings?|invitations?)|"
            r"how much time|workload|missed|am i (late|behind))\b|"
            r"জমা|ডেডলাইন|করণীয়|করণীয়|বাকি কাজ|কী করব|কি করব|কী করতে হবে|কোনটা আগে|আগে কোনটা|মিস করেছি|দেরি")
CONTENT_CUE = (r"\b(explain|what is|what are|what does|what's|define|definition|describe|difference|differ|compare|example|examples|"
               r"why|suggest|discussion|discuss|summari[sz]e|meaning|mean by|concept|principles?|pattern|model|diagram|architecture|"
               r"lecture|reading|tell me about|how (do|does|can|should|would|to) (i |we |you )?(draw|design|write|model|use|apply|"
               r"implement|choose|structure|build|test|document|create|make)|questions about|ideas for)\b|"
               r"বুঝিয়ে|বুঝিয়ে|ব্যাখ্যা|কাকে বলে|মানে কী|উদাহরণ|পার্থক্য|কেন|কীভাবে|সহজ বাংলায়|সম্পর্কে|ধারণা|নীতি|প্যাটার্ন|মডেল")


def is_content(q):
    """A question about course content, not about one's own tasks: it goes to course material and the model."""
    s = (q or '').lower()
    return bool(re.search(CONTENT_CUE, s)) and not re.search(TASK_CUE, s)


def intent(q):
    s = (q or '').lower()
    if is_content(q):
        return None
    for name, rx in INTENTS:
        if re.search(rx, s):
            return name
    return None


def answer(db, user, question, lang='en'):
    """Returns (text, links) built only from LMS records; None if the question needs course knowledge or AI."""
    it = intent(question)
    if it is None:
        return None
    s = E.student_summary(db, user)
    tasks = s['tasks']
    bn = lang == 'bn'

    def line(x):
        due = f', {"শেষ সময়" if bn else "due"} {E._fmt(x["due"])}' if x['due'] else ''
        return f'{x["title"]} ({x["course"]}){due}' + ('' if bn else f'. {x["why"]}')
    from ..models import now
    from datetime import timedelta
    t = now()
    if it == 'next':
        if not tasks:
            return ('এখন কোনো কাজ বাকি নেই।' if bn else 'Nothing needs your attention right now.'), []
        x = tasks[0]
        return ((f'প্রথমে করুন: {line(x)}।' if bn else f'Start with {line(x)}'), [(x['title'], x['url'])])
    if it in ('today', 'week', 'overdue'):
        if it == 'today':
            sel = [x for x in tasks if x['due'] and t <= x['due'] <= t + timedelta(hours=24)]
        elif it == 'overdue':
            sel = [x for x in tasks if x['due'] and x['due'] < t]
        else:
            sel = [x for x in tasks if x['due'] and t <= x['due'] <= t + timedelta(days=7)]
        if not sel:
            return ('এই সময়ে কোনো কাজ বাকি নেই।' if bn else 'Nothing is due in that period.'), []
        head = (f'{len(sel)}টি কাজ:' if bn else f'{len(sel)} item{"s" if len(sel) != 1 else ""}:')
        return head + '\n' + '\n'.join(f'• {line(x)}' for x in sel[:8]), [(x['title'], x['url']) for x in sel[:8]]
    if it == 'workload':
        wl = s['workload']
        return ((f'আনুমানিক কাজের সময়: আজ {E.human_range(*wl["today"])}, এই সপ্তাহে {E.human_range(*wl["week"])}। এটি একটি অনুমান।' if bn else
                 f'Estimated workload: today {E.human_range(*wl["today"])}, this week {E.human_range(*wl["week"])}. These are estimates.'), [])
    if it == 'team':
        sel = [x for x in tasks if x['kind'] in ('meeting', 'team', 'feedback')]
        if not sel:
            return ('টিমের কোনো কাজ বাকি নেই।' if bn else 'No team items are waiting for you.'), [('Team', '/student/team')]
        return '\n'.join(f'• {line(x)}' for x in sel[:6]), [(x['title'], x['url']) for x in sel[:6]]
    if it == 'feedback':
        return (('আপনার প্রকাশিত নম্বর ও ফিডব্যাক "My progress" পাতায় আছে।' if bn else
                 'Your released marks and feedback are on My progress; unreleased marks are not shown anywhere until your teacher releases them.'),
                [('My progress', '/student/progress')])
    return None
