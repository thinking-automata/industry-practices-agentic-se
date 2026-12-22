"""2.7.0: the complete LMS setup of course 1, CSE-AgenticSE, taken from the course's own sources only.

Sources (named on every block):
  OVERVIEW  docs/course-overview.md (the published v3 overview, updated for the free toolchain, 17 December 2026)
  POLICY    policies/ai-tools-policy.md
  WEEKS     weeks/week-NN/README.md and, for Weeks 1 and 2, details.md
  TEMPL     templates/*.md
  DECIDE    docs/lms-audit/decisions-2026-12.md (course decisions of 18 December 2026)
  DESIGN    Industry_Practices_in_Agentic_SE_Course_Design_v3.docx (Draft v3, November 2026): rubric (9.1), peer evaluation
            (9.2), viva guide (9.3), industry visits (8.4), team roles (8.1), charter (8.2), problem pack (8.3), SLT, lab blocks (6)
Where the repository and the design differ, the repository (newer) wins and the difference is listed in GAPS.
Nothing here is invented: an item no source covers is listed in GAPS and left for the course lead.
"""

CODE = 'CSE-AgenticSE'
STREAMS = ('Stream A: industry thinking (Md. Shamim Hossain)', 'Stream B: hands-on labs (Orangebd SMEs)')   # OVERVIEW

# ---------------------------------------------------------------- course information (teacher › Course › Insights)
INSIGHTS = {
    # OVERVIEW "Why this course", "How students learn"; DESIGN 1.3 (course description)
    'description': (
        "An industry-led course that prepares final-year students for professional software engineering in the age of AI agents. "
        "It is taught with Orangebd under the Department–Orangebd MoU.\n\n"
        "Graduates know the theory but struggle in their first industry job: they have not worked on real problems, in real teams, to "
        "professional standards, and they are unsure how to use AI tools well. This course is designed for students who graduate in 2028 "
        "and later, when AI agents do most of the hands-on labour of software work. The skills that matter then are understanding the "
        "problem, the process and the people, judging what the agents produce, deciding, and delivering as a team.\n\n"
        "The course has two connected streams. Stream A, the major part, is led by Md. Shamim Hossain and is deliberately non-technical "
        "and tool-independent: industry thinking, standards, design thinking, as-is/to-be process, project management and Scrum, team "
        "dynamics and conflict management, through real Orangebd cases. In Stream B, Orangebd's subject-matter experts turn that thinking "
        "into hands-on skill: AI coding agents from Week 1 (GitHub Copilot and a local Ollama model), Git and GitHub, BPMN, prototyping "
        "with Lovable, and building the product with the agent, run as Scrum sprints. Every idea taught in Stream A is applied in Stream B "
        "within one or two weeks.\n\n"
        "How students learn: agents do the labour; students brainstorm, understand, explain and decide. Every task follows five steps: "
        "Ask → Inspect → Explain → Challenge and improve → Log. Marks go to understanding and judgement, not typing. All required tools "
        "are free.\n\n"
        "Teams of 4–5 students take a real problem from as-is analysis to a working, released product. There is no written exam: "
        "students are assessed through four project gates, an AI usage log, participation, and individual evidence of contribution."),
    # OVERVIEW "Course outcomes (OBE)"
    'outcomes': (
        "CO1 Explain how software is delivered in industry and apply relevant industry standards.\n"
        "CO2 Apply design thinking to understand users and frame the right problem.\n"
        "CO3 Analyse an as-is process and design an improved to-be process.\n"
        "CO4 Model processes in BPMN 2.0 and prototype a solution with AI tools.\n"
        "CO5 Build and release a working product with an AI coding agent, verifying its output.\n"
        "CO6 Plan and run a project with Scrum; manage team dynamics and conflict.\n"
        "CO7 Communicate with clients and leadership; reflect on trends, ethics and career."),
    # DESIGN 3 (CO, PO and where each is assessed); POs as listed in the department syllabus
    'co_po': (
        "CO1 → PO1, PO6 · assessed in Gates 1–4 and the viva\n"
        "CO2 → PO2, PO4 · Gate 1\n"
        "CO3 → PO2, PO3 · Gates 1–2\n"
        "CO4 → PO3, PO5 · Gate 2\n"
        "CO5 → PO3, PO5, PO8 · Gate 3 and the AI usage log\n"
        "CO6 → PO9, PO11 · Gate 3, peer review and the viva\n"
        "CO7 → PO8, PO10, PO12 · Gate 4, reflection and the viva\n\n"
        "Programme outcomes (MBSTU CSE): PO1 Engineering knowledge, PO2 Problem analysis, PO3 Design/development of solutions, "
        "PO4 Investigation, PO5 Modern tool usage, PO6 The engineer and society, PO7 Environment and sustainability, PO8 Ethics, "
        "PO9 Individual and team work, PO10 Communication, PO11 Project management and finance, PO12 Lifelong learning."),
    # OVERVIEW "Course at a glance", DESIGN 2, 6, 8.1–8.4 and SLT
    'syllabus': (
        "Placement: Fourth Year First Semester (Level 4, Term 1).\n"
        "Credits: 3.0 (Student Learning Time 120 hours; Credit = SLT/40).\n"
        "Contact hours: 42 face-to-face: Stream A 2 hours a week (28 hours) and Stream B 1 hour a week (14 hours), plus mentor check-ins.\n"
        "Prerequisites: CSE3105 Software Engineering, CSE2203 Database Management Systems, CSE3107 Multimedia and Web Engineering.\n"
        "Partner: Orangebd, under the Department–Orangebd MoU.\n"
        "Teaching team: Md. Shamim Hossain (Stream A, course lead); Orangebd subject-matter experts (Stream B labs); 1–2 Orangebd "
        "mentors per team.\n\n"
        "Stream B lab blocks: Weeks 1–3 discovery toolkit (stakeholder interviews, problem canvas, personas, journey maps). Weeks 4–6 "
        "BPMN process design (as-is and to-be). Weeks 7–8 prototyping with Lovable and user tests. Weeks 9–11 building with the AI agent "
        "in Scrum sprints (specs, review of agent output, tests, integration, release; the AI usage log is kept throughout). Weeks 12–14 "
        "finish and present (accessibility and usability fixes, documentation, demo preparation).\n\n"
        "Team roles (rotating after each gate): product owner (client voice), Scrum master, process analyst (BPMN), designer and "
        "prototype lead, build lead, quality and release lead.\n\n"
        "Team charter: in Week 1 each team writes and signs a one-page charter in the LMS: goals, roles, working hours, communication, "
        "decision rules, and how disagreements are raised and escalated (team first, then Scrum master, then mentor). It is revisited in "
        "the Week 10 retrospective.\n\n"
        "Problem pack: real, anonymised problems from Orangebd's portfolio, each a process that can be studied as-is and redesigned, with "
        "a client brief, users, constraints and a mentor.\n\n"
        "Industry visits: each team makes one half-day visit to Orangebd between Weeks 4 and 12 (about three teams per visit): a real "
        "stand-up and client review, a real as-is/to-be and BPMN artefact from a live project, 30 minutes with the mentors and a short "
        "careers Q&A. Each student then submits a one-page reflection, counted under Participation.\n\n"
        "Student learning time (120 hours): Stream A sessions 28; Stream B labs 14; mentor check-ins 7; industry visit and reflection 4; "
        "team project work 45; independent reading and preparation 14; gates, Demo Day and viva 8."),
    # OVERVIEW "Weekly plan"; WEEKS (visits); DECIDE (Friday 23:59 Asia/Dhaka)
    'schedule': (
        "Week 1 · How industry really works · Team formation, problem pack, tool setup with AI agents\n"
        "Week 2 · Thinking before building · Stakeholder interviews, AI-grouped themes, problem canvas, GitHub Issues and Projects\n"
        "Week 3 · Design thinking I: empathise and define · Personas and journey maps\n"
        "Week 4 · As-is analysis · BPMN 2.0 basics; as-is model · Industry visits: teams 1–3\n"
        "Week 5 · Industry standards · As-is review · Gate 1 (15%)\n"
        "Week 6 · To-be design · To-be BPMN; user stories\n"
        "Week 7 · Design thinking II: ideate, prototype, test · Prototyping with Lovable · Industry visits: teams 4–6\n"
        "Week 8 · From process to product · User testing · Gate 2 (20%)\n"
        "Week 9 · Project management and Scrum · Sprint 1 planning; agent lab I: spec-driven development\n"
        "Week 10 · Team dynamics and conflict management · Sprint 1 review and retrospective; agent lab II · Industry visits: teams 7–9\n"
        "Week 11 · Quality and responsible practice · Sprint 2; agent lab III · Gate 3 (20%)\n"
        "Week 12 · Industry trends · Accessibility and usability fixes; documentation · Industry visits: remaining teams\n"
        "Week 13 · Presenting to clients and leadership; careers · Demo rehearsal; individual vivas\n"
        "Week 14 · Wrap-up · Gate 4: Demo Day with judges (25%)\n\n"
        "Weekly rhythm: team deliverables and weekly reflections are due on Friday at 23:59 (Asia/Dhaka). Team formation closes at the "
        "end of Week 1, Friday 23:59. The calendar dates appear here once the term dates are set."),
    # OVERVIEW "Reading list (indicative)"; DESIGN 11 adds the standards handouts and the official tool documentation
    'reading': (
        "Brown, Change by Design, revised ed., Harper Business, 2019\n"
        "Norman, The Design of Everyday Things, revised ed., Basic Books, 2013\n"
        "Dumas, La Rosa, Mendling and Reijers, Fundamentals of Business Process Management, 2nd ed., Springer, 2018\n"
        "OMG, Business Process Model and Notation (BPMN) 2.0.2 (online)\n"
        "Schwaber and Sutherland, The Scrum Guide, 2020 (online, free)\n"
        "Project Management Institute, PMBOK Guide, 7th ed., 2021\n"
        "Lencioni, The Five Dysfunctions of a Team, Jossey-Bass, 2002\n"
        "Cagan, Inspired, 2nd ed., Wiley, 2018\n"
        "Winters, Manshreck and Wright, Software Engineering at Google, O'Reilly, 2020\n"
        "Chacon and Straub, Pro Git, 2nd ed., Apress, 2014 (free online)\n"
        "Summaries of ISO/IEC 25010, ISO/IEC/IEEE 29148, ISO/IEC 27001 and WCAG 2.2 (handouts)\n"
        "Official documentation of the tools used in the course"),
    # POLICY (rules 1–7); OVERVIEW (assessment); DESIGN 7 (peer factor), 9.2; DECIDE (e)
    'policies': (
        "AI tools. AI first: AI assistants and agents are the main way of working, from Week 1, in both streams; your job is to direct, "
        "check and explain the work. You are responsible for anything you submit, whoever or whatever produced it. Log every AI use each "
        "week in your team's AI usage log (tool, purpose, what you accepted, what you changed, how you checked it). Verify AI output "
        "like any other work: check facts against a source, run the code, read the diff. Never paste passwords, API keys, tokens or real "
        "personal data into an AI tool; use the anonymised data your mentor provides. Agents work on a branch, never on main; read every "
        "diff and approve commands one at a time; interview notes and client documents go only to the local model.\n\n"
        "Understanding your work. In every review and in the individual viva you must explain any part of your work. Work you cannot "
        "explain counts against you.\n\n"
        "Assessment. There is no written exam. Group gate marks are adjusted per student by a peer-evaluation factor (0.8–1.1), set by "
        "the teacher after reviewing the anonymous peer evaluations at Gates 2, 3 and 4; ratings never become marks automatically.\n\n"
        "Deadlines. Team deliverables and weekly reflections are due on Friday at 23:59, Asia/Dhaka time."),
}

GATE_RUBRIC = [   # DESIGN 9.1: applied to each gate's evidence
    ('Problem and user insight', 'Grounded in user evidence; client agrees', 'Mostly grounded; some assumptions', 'Assumed, not validated'),
    ('Process analysis', 'As-is accurate with measured pain points; to-be clearly better', 'Reasonable but partly vague', 'Missing or copied'),
    ('Standards and practice', 'Relevant standards applied; industry rhythm followed', 'Partly applied', 'Ignored'),
    ('Teamwork and Scrum', 'Sprints planned and reviewed; conflicts handled openly and resolved', 'Scrum used irregularly; some unresolved friction',
     'No visible process; conflict ignored'),
    ('Solution quality', 'Prototype/product works, tested, reviewed', 'Works with gaps', 'Fragile or untested'),
    ('Responsible AI', 'AI output verified and logged; risks handled', 'Mostly verified', 'Unverified AI output'),
    ('Communication', 'Clear for both technical and client audiences', 'Clear for one audience', 'Unclear'),
]


def rubric_table():
    rows = '\n'.join(f'| {c} | {e} | {a} | {w} |' for c, e, a, w in GATE_RUBRIC)
    return '| Criterion | Excellent (85–100%) | Acceptable (60–84%) | Weak (0–59%) |\n|---|---|---|---|\n' + rows


# ---------------------------------------------------------------- assessments (OVERVIEW "Assessment"; DESIGN 7, 9)
# key = the weighting key in settings.DEFAULT_WEIGHTS (already identical to the design's table)
GATES = [
    ('gate1', 'Gate 1: Problem and as-is', 5, 15,
     'Problem statement, user research, personas, journey map, as-is BPMN with pain points.', 'CO1, CO2, CO3'),
    ('gate2', 'Gate 2: To-be design and prototype', 8, 20,
     'To-be BPMN, KPIs, user stories, Lovable prototype, user-test findings.', 'CO1, CO3, CO4'),
    ('gate3', 'Gate 3: Working product', 11, 20,
     'Product built with the AI agent, reviewed and tested; sprint backlog, review and retrospective notes; industry code review by '
     'Orangebd.', 'CO1, CO5, CO6'),
    ('gate4', 'Gate 4: Demo Day', 14, 25,
     'Live demo to judges: problem, as-is to to-be story, product, impact.', 'CO1, CO7'),
]
PEER_GATES = (('gate2', 8), ('gate3', 11), ('gate4', 14))   # DESIGN 9.2: anonymous peer evaluation at Gates 2, 3 and 4

VIVA = [   # DESIGN 9.3: about 10 minutes per student, Week 13
    "Explain the as-is pain point your team found and how the to-be process fixes it",
    "Walk through one part of the process model or prototype you made",
    "Show your Git history and one piece of code you reviewed or corrected from the AI agent",
    "Describe one disagreement in your team and how it was resolved",
    "Which industry standard mattered most in your project, and why?",
]


def gate_description(key, title, week, weight, evidence, cos):
    peer = (' Each student then completes the anonymous peer evaluation for this gate.' if key in dict(PEER_GATES) else '')
    return (f"{evidence}\n\n**Team work:** every member submits the team's evidence here, so each student has a record; marks are per "
            f"student.{peer}\n\n**Weight:** {weight}% of the course mark. Group gate marks are adjusted per student by the "
            f"peer-evaluation factor (0.8–1.1) after the teacher's review.\n\n**Course outcomes:** {cos}\n\n"
            f"**Due:** Friday of Week {week}, 23:59 (Asia/Dhaka). The date appears once the term dates are set.\n\n"
            f"**Rubric** (applied to each gate's evidence):\n\n{rubric_table()}\n\n"
            "**AI:** allowed within the course's AI tools policy: log every use in the AI usage log and verify what you hand in.")


OTHER = [   # the non-gate parts of the weighting; marked by the teacher (no student upload)
    ('ai_log', 'AI usage log', None, 5,
     "Your team keeps the AI usage log every week in the LMS (Reflections › AI usage log): tool, purpose, what you accepted, what you "
     "changed, and how you checked it. It is marked at the end of the course for honesty and verification, not for the amount of "
     "AI use.", 'CO5'),
    ('participation', 'Participation', None, 5,
     "Stream A discussions, labs, Scrum events, and your one-page industry visit reflection (Reflections › Industry visit "
     "reflection).", 'CO6, CO7'),
    ('individual', 'Individual: viva, Git record and peer review', 13, 10,
     "An individual viva of about 10 minutes in Week 13 on your own contribution, your Git record, and the peer reviews.\n\n"
     "**The viva asks you to:**\n\n" + '\n'.join(f'- {v}' for v in VIVA) +
     "\n\nGit work is judged by its quality, never by counting commits.", 'CO1, CO6, CO7'),
]
TASK_AI = {'gate1': 'open', 'gate2': 'open', 'gate3': 'open', 'gate4': 'open'}   # POLICY: AI first, logged and verified

# ---------------------------------------------------------------- recurring and one-off activities
AI_LOG_FORM = {   # TEMPL ai-usage-log.md (its columns) and POLICY rule 3; weekly, one per team
    'title': 'AI usage log',
    'intro': "Your team's weekly record of AI use, worth 5% of the course mark. Add every use of an AI tool for project work this "
             "week. See the AI tools policy.",
    'questions': [{'id': 'entries', 'label': "This week's AI use", 'type': 'long', 'required': True,
                   'help': 'One line per use: date, who, tool, purpose, what we accepted, what we changed, how we checked it.'}],
    'source': 'repo:templates/ai-usage-log.md',
}
VISIT_FORM = {   # DESIGN 8.4: one-page reflection after the team's industry visit, counted under Participation
    'title': 'Industry visit reflection',
    'intro': "One page after your team's half-day visit to Orangebd (Weeks 4–12). It counts under Participation.",
    'questions': [{'id': 'reflection', 'label': 'Your reflection on the visit', 'type': 'long', 'required': True,
                   'help': 'What you saw at the stand-up and the client review, the as-is/to-be and process artefacts of a live project, '
                           'your time with the mentors and the careers Q&A, and what you take back to your team.'}],
    'source': 'design-v3:8.4',
}
VISITS = {4: 'teams 1–3', 7: 'teams 4–6', 10: 'teams 7–9', 12: 'remaining teams'}   # OVERVIEW weekly plan; DESIGN 8.4

# ---------------------------------------------------------------- weeks (WEEKS; OVERVIEW weekly plan; DESIGN 4, 5, 6)
LAB_BLOCK = {**{w: 'Discovery toolkit (Weeks 1–3)' for w in (1, 2, 3)}, **{w: 'Process design in BPMN 2.0 (Weeks 4–6)' for w in (4, 5, 6)},
             **{w: 'Prototyping with Lovable (Weeks 7–8)' for w in (7, 8)},
             **{w: 'Building with the AI agent, in Scrum sprints (Weeks 9–11)' for w in (9, 10, 11)},
             **{w: 'Finish and present (Weeks 12–14)' for w in (12, 13, 14)}}
WEEKS = {
    1: ('How industry really works', True,
        'Client, product, team, delivery; why projects fail; what "ownership" means. Orangebd case: a project that went wrong and what fixed it.',
        'Team formation (4–5); problem pack released; roles; tool setup with the AI agents (GitHub Copilot, local Ollama + Aider).',
        'Team charter and problem ranking in the LMS. Teams form by Friday 23:59.',
        ['Explain the four parts of an industry project: client, product, team and delivery',
         'Describe how a software company takes a project from tender to release and support',
         'Give common reasons why projects fail, and explain what ownership means',
         'Work in a team of 4 or 5 with a clear starting role (a team of 3 only when the class numbers do not divide)',
         "Use Git and GitHub to clone a repository, commit, open a pull request and review a teammate's work",
         'Use two free AI agents, GitHub Copilot and a local model with Ollama and Aider, from the course image',
         'Direct an agent to make a change on a branch, read its diff, explain it, decide whether to keep it, and log it',
         'Judge agent output: spot what it missed, what it invented, and when to use the local model instead']),
    2: ('Thinking before building', True,
        'Problem before solution; first principles; systems thinking; asking the right questions. Orangebd case: a client request that was really a different problem.',
        'Stakeholder interviews with the mentor; AI-grouped themes with the local model; problem canvas; GitHub Issues and Projects via the agent.',
        'Interview notes, themes, problem canvas v1 and the stakeholder map.',
        ["Tell a client's request apart from the client's real problem",
         "Use first principles, the iceberg model and the 5 Whys to move from symptoms to root causes, and judge an AI's version of them",
         'Ask open questions and run a respectful, human stakeholder interview',
         'Use a local model to group anonymised notes into themes, and check every theme against real quotes',
         "Cross-check an AI's grouping with a deterministic script, and explain the differences",
         'Direct Copilot CLI to track findings and questions as GitHub Issues on a Projects board, approving each command',
         'Get an agent to draft a Mermaid stakeholder map and a problem canvas v1, then correct them',
         "Explain any part of your team's work and log every AI use"]),
    3: ('Design thinking I: empathise and define', False,
        "Observing users; interviews; journeys; framing the problem statement. Orangebd case: a citizen service seen through the citizen's eyes.",
        'Personas and journey maps from interview evidence, drafted with the agent.', 'Two personas and one journey map.', []),
    4: ('As-is analysis', False,
        'Walking the real process; documents, hand-offs, delays, rework; measuring the pain. Orangebd case: as-is study of a government service.',
        'BPMN 2.0 basics: model today\'s process with the agent.', 'As-is process model with pain points.', []),
    5: ('Industry standards', False,
        'What standards are for and how clients use them: requirements (ISO/IEC/IEEE 29148), quality (ISO/IEC 25010), security (ISO/IEC 27001 awareness), accessibility (WCAG 2.2), process notation (BPMN 2.0). Orangebd case: standards in a tender or contract.',
        'Review the as-is model with your mentor.', 'Gate 1: Problem and as-is (15%).', []),
    6: ('To-be design', False,
        'Simplify, digitise, integrate; one-stop thinking; KPIs; change management and adoption. Orangebd case: as-is to to-be in a one-stop service platform.',
        'Model the improved process in BPMN; derive user stories.', 'To-be process model and user stories.', []),
    7: ('Design thinking II: ideate, prototype, test', False,
        'Generating options; cheap prototypes; learning from users fast. Orangebd case: a design that changed after user feedback.',
        'Build a clickable prototype of the to-be service with Lovable (free plan).', 'Prototype link.', []),
    8: ('From process to product', False,
        'Scope, MVP, priorities, trade-offs; saying no. Orangebd case: scoping a large public-sector project.',
        'Test the prototype with real users.', 'Gate 2: To-be design and prototype (20%). Peer evaluation for Gate 2.', []),
    9: ('Project management and Scrum (high level)', False,
        'Why projects need managing; scope, schedule, cost, quality, risk and stakeholders; plan-driven vs agile; Scrum roles, events and artefacts; backlog and increment; estimation and velocity in plain terms. Orangebd case: how a sprint and a client review run at Orangebd.',
        'Plan Sprint 1; product backlog; agent lab I: specification first.', 'Sprint 1 backlog.', []),
    10: ('Team dynamics and conflict management', False,
         'Forming–storming–norming–performing; roles; trust and psychological safety; team dysfunctions; sources of conflict; five conflict-handling styles; giving and receiving feedback; escalation; working with clients under pressure. Orangebd case: a team conflict and how it was resolved.',
         'Sprint 1 review and retrospective; agent lab II: features, review of agent output, tests.', 'Retrospective notes; updated team charter.', []),
    11: ('Quality and responsible practice', False,
         'Definition of done; review culture; quality without slowing down; ethics, data privacy, security awareness, accessibility, responsible use of AI. Orangebd case: protecting citizen data.',
         'Sprint 2; agent lab III: integration, hardening, release.', 'Gate 3: Working product (20%). Peer evaluation for Gate 3.', []),
    12: ('Industry trends', False,
         "Digital government, fintech, platforms, AI in organisations; what is changing next. Orangebd case: market view from the CEO's seat.",
         'Accessibility and usability fixes; documentation with the agent.', 'Accessibility fixes; user guide.', []),
    13: ('Presenting to clients and leadership; careers', False,
         'Telling the value story to clients and leadership; roles in the agentic era; CVs, portfolios, internships.',
         'Demo rehearsal with mentors; individual vivas.', 'Demo script; individual viva.', []),
    14: ('Wrap-up', False, 'Lessons learned; Demo Day.',
         'Demo Day with judges; internship pathway.', 'Gate 4: Demo Day (25%). Peer evaluation for Gate 4.', []),
}


def week_content():
    out = {}
    for w, (title, ready, stream_a, stream_b, team, goals) in WEEKS.items():
        visit = f' Industry visits: {VISITS[w]}.' if w in VISITS else ''
        out[str(w)] = {
            'title': title, 'outline': not ready,
            'intro': ('Ready: the full week (journey, Stream A, Stream B lab, homework and slides) is in the week pages.' if ready else
                      'Outline: the session topics are set; the full materials are added before the week is taught.'),
            'objectives': goals or ['Not written yet: this week is an outline. The goals are added with the full materials.'],
            'lecture': f'Stream A (2 hours, Md. Shamim Hossain): {stream_a}',
            'practical': f'Stream B lab (1 hour, Orangebd subject-matter experts): {stream_b}',
            'tutorial': f'Lab block: {LAB_BLOCK[w]}.',
            'reading': 'The course reading list (Course page). Week-specific readings are added with the full materials.' if not ready
                       else 'In the week pages (details and homework), and the course reading list.',
            'team': team + visit,
        }
    return out


WELCOME = {   # drafted from OVERVIEW, DECIDE and the Week 1 pages; saved hidden (a draft) for Md. Shamim Hossain to edit and publish
    'title': 'Welcome to Industry Practices in Agentic Software Engineering',
    'body': (
        "Welcome to the course. Over 14 weeks your team of 4–5 will take a real, anonymised Orangebd problem from understanding the "
        "people and today's process to a working, released product.\n\n"
        "Stream A (2 hours a week, with me) is about industry thinking: problems before solutions, design thinking, as-is and to-be "
        "processes, standards, Scrum, and working well as a team. Stream B (a 1-hour lab each week, with Orangebd's experts) turns that "
        "into hands-on work with free AI agents.\n\n"
        "In this course agents do the labour and you brainstorm, understand, explain and decide. Log every AI use and be ready to explain "
        "any part of your work. There is no written exam: four project gates, the AI usage log, participation and an individual viva.\n\n"
        "To start: open Week 1 in Learning materials and set up the course image; join or form your team in the team matrix by Friday of "
        "Week 1 at 23:59; then sign your team charter and rank the problems in the LMS.\n\n"
        "Md. Shamim Hossain"),
}

START_HERE = [   # shown to the course's teachers on the dashboard until ticked (one list per teacher)
    ('ai_notice', 'Confirm the AI notice once (My AI assistant), so your own AI help can be used.', '/assistant/settings'),
    ('term_dates', 'Set the term dates (Admin › Terms). Deadlines, gate due dates and peer-evaluation windows then appear by themselves.',
     '/admin/terms'),
    ('welcome', 'Read the welcome announcement (saved as a draft in your name), edit it if you like, and show it to students.',
     '/teacher/announcements'),
    ('course_info', 'Check the course information: description, outcomes, CO–PO map, syllabus, schedule, reading list and policies.',
     '/teacher/course#insights'),
    ('gates', 'Check the four gates and the other marked parts (evidence, rubric, weights).', '/teacher/tasks'),
    ('quizzes', 'Check which quizzes are open: Week 1 quizzes and the practice sets are open, the Week 2 graded quiz is locked.',
     '/teacher/quizzes'),
    ('staff', 'Add the Stream B experts and team mentors as teaching assistants when their names are known.', '/teacher/staff'),
    ('visits', 'Once the teams exist, plan the industry visits (Weeks 4, 7, 10 and 12) as team meetings.', '/teacher/teams'),
]

# Items the sources do not settle. Reported, and left for the course lead; nothing below was invented.
GAPS = [
    'Term dates: the 2026-27 term has no start or end date, so no deadline, gate due date or peer-evaluation window has a calendar date yet.',
    'Weeks 3–14: only outlines exist (session topics, the lab and the team deliverable). Learning goals, week readings, journeys, slides and homework are not written yet.',
    'Quizzes: graded quizzes and practice sets exist for Weeks 1 and 2 only; Weeks 3–14 have none (private assessments repository).',
    'Stream B experts and team mentors: not named in any source, so none is set up as staff.',
    'Attendance rule: no source sets one (the design counts participation at 5% but gives no attendance requirement).',
    'Late work on the gates: no source sets a penalty; gates accept late work and mark it late (the LMS default), until the course lead decides.',
    'Gate due time: the sources give the week only; Friday 23:59 is used, from the decision that team deliverables are due Friday 23:59.',
    'Peer-evaluation window: the design says "at Gates 2, 3 and 4" without a length; the forms open at the gate deadline and close 7 days later.',
    'Marks scale: the design gives weights and rubric bands in percent; each marked part is out of 100.',
    'Industry visit dates and the team rota: teams 1–3, 4–6, 7–9 and the rest in Weeks 4, 7, 10 and 12, but teams are not formed yet, so no visit meetings exist.',
    'Problem pack: the problems are "to be finalised by Orangebd"; none is in the LMS.',
    'Tools: the design v3 names Lovable and Claude as core; the published course (newer) uses free GitHub Copilot and a local Ollama model, with Lovable in Week 7 and Claude Code optional. The setup follows the published course.',
    'Points the design leaves open with the department: written component (if university rules require one), core or elective, the formal role of the course teacher, tool funding, and ownership of student code.',
    'Test data on course 1 was left untouched: the "Test Announcement", the team names "Team 2" and "Test Team", and the existing "Peer feedback" form, which is switched on with no window.',
]
