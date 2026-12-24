"""The demonstration course's content (DEMO-SE301, Software Engineering). All people are fictional; addresses use the
reserved domain demo.example. Week 1-2 adapt the public introduction of the course's own Week 1-2; the rest is written for the
demo. The demo quizzes are original practice material for the demo only: they are not the course's graded quizzes."""

DOMAIN = 'demo.example'
CODE = 'DEMO-SE301'
DATASET_VERSION = 1

STAFF = [  # key, full name, demo role, email local part, tutorial group (TAs)
    ('admin', 'Morgan Ellis', 'demo_admin', 'admin', None),
    ('coord', 'Dr Amelia Rahman', 'faculty', 'coordinator', None),
    ('faculty', 'Dr Daniel Carter', 'faculty', 'faculty', None),
    ('ta1', 'Sarah Ahmed', 'ta', 'ta01', 'Tutorial A'),
    ('ta2', 'James Wilson', 'ta', 'ta02', 'Tutorial B'),
    ('ta3', 'Nadia Hassan', 'ta', 'ta03', 'Tutorial C'),
]

# featured personas first (the Demo Centre lists them), then 51 more; varied, fictional, no real people
FEATURED = [  # key, name, scenario shown in the Demo Centre
    ('alex', 'Alex Morgan', 'Typical active student, member of Team 02'),
    ('emma', 'Emma Chen', 'High-performing student'),
    ('liam', 'Liam Patel', 'Student with several missing submissions'),
    ('sofia', 'Sofia Ahmed', 'Student without a team'),
    ('noah', 'Noah Williams', 'Created Team 02; has invited Olivia'),
    ('olivia', 'Olivia Hassan', 'Has a pending team invitation'),
    ('ethan', 'Ethan Lee', 'Quiz attempt management (an attempt to void)'),
    ('mia', 'Mia Carter', 'Recently enrolled'),
    ('ava', 'Ava Rahman', 'First-time sign-in: sees the guided tour'),
]
OTHERS = [
    'Arif Hossain', 'Priya Nair', 'Lucas Martin', 'Fatima Begum', 'Kenji Watanabe', 'Grace Okafor', 'Tanvir Islam', 'Chloe Dubois',
    'Rafiq Uddin', 'Hannah Schmidt', 'Omar Farouk', 'Isabella Rossi', 'Nusrat Jahan', 'Daniel Kim', 'Amara Nwosu', 'Sami Haddad',
    'Leah Cohen', 'Imran Chowdhury', 'Zoe Thompson', 'Mateo Garcia', 'Tasnim Akter', 'Ryan O\'Connor', 'Aisha Siddiqui', 'Felix Wagner',
    'Mariam Sultana', 'Jonah Brooks', 'Yuki Sato', 'Rahim Mia', 'Elena Petrova', 'Kofi Mensah', 'Sadia Rahman', 'Ben Carter',
    'Lina Haddad', 'Shakil Ahmed', 'Nora Lindqvist', 'Diego Alvarez', 'Farhana Yasmin', 'Tom Becker', 'Anika Das', 'Samuel Adeyemi',
    'Rumana Khatun', 'Oscar Nilsson', 'Mehedi Hasan', 'Julia Novak', 'Tahmid Karim', 'Ines Silva', 'Joy Barua', 'Max Fischer',
    'Shirin Akhter', 'Victor Moreau', 'Nadia Karim',
]

WEEKS = [  # topic, introduction, objectives, lecture, reading, tutorial, practical, team activity
    ('Introduction to Software Engineering',
     'Meet the industry view of software, form your team, and start working with two free AI agents: the agents do the labour; you brainstorm, understand, explain and decide.',
     ['Describe how software is built and maintained in industry', 'Explain the roles in a small product team', 'Set up the course tools'],
     'How industry really works: products, teams, releases.', 'Course handbook, chapter 1; "What is software engineering?" (lecture notes).',
     'Introductions; how this course runs; team formation rules.', 'Install the tools and run the first exercise with an AI agent.', 'Form your project team of four (team matrix).'),
    ('Agile development',
     'Think before building: look at a real problem the way a product team does, then plan the first sprint together.',
     ['Explain Scrum roles, events and artefacts', 'Write a team agreement', 'Plan a two-week sprint'],
     'Agile values, Scrum and Kanban in practice.', 'Scrum Guide (summary sheet); team agreement template.', 'Sprint planning walkthrough with a sample backlog.',
     'Write your team agreement and first sprint plan.', 'First team meeting: agreement and sprint plan.'),
    ('Requirements engineering', 'From stakeholder needs to user stories with measurable acceptance criteria.',
     ['Elicit requirements from stakeholders', 'Write user stories with acceptance criteria', 'Separate functional and non-functional requirements'],
     'Requirements elicitation and specification.', 'Requirements chapter; INVEST checklist.', 'Turning interview notes into user stories.',
     'Assignment 01: requirements analysis.', 'Backlog grooming with your product owner.'),
    ('Software modelling', 'Use cases, domain models and sequence diagrams as thinking tools.',
     ['Draw a use-case diagram', 'Build a domain model', 'Read and write a sequence diagram'],
     'UML for practitioners.', 'Modelling chapter; diagram cheat sheet.', 'Modelling the room-booking domain.',
     'Model the core flow of your project.', 'Review each other\'s diagrams.'),
    ('Software architecture', 'Choosing a structure that supports change: layers, services, and the trade-offs.',
     ['Compare architectural styles', 'Record an architecture decision', 'Identify quality attributes'],
     'Architecture styles and decisions.', 'Architecture chapter; ADR template.', 'Writing an architecture decision record.',
     'Assignment 02: system architecture proposal (team).', 'Architecture review in your team.'),
    ('Software design', 'Good design inside the architecture: cohesion, coupling and design patterns.',
     ['Apply SOLID principles', 'Choose a design pattern for a problem', 'Run a design review'],
     'Object-oriented design and patterns.', 'Design chapter; pattern catalogue (selected).', 'Design review of a sample module.',
     'Design review and weekly reflection.', 'Design review meeting with minutes.'),
    ('Implementation', 'Collaborative development with version control, branches and pull requests.',
     ['Use feature branches and pull requests', 'Write readable code', 'Integrate continuously'],
     'Version control and collaborative coding.', 'Git workflow guide.', 'Branching and review practice.',
     'Implement the first feature end to end.', 'Daily stand-ups this week.'),
    ('Software testing', 'Planning tests that find defects early: unit, integration and acceptance tests.',
     ['Write a test plan', 'Design test cases with equivalence classes', 'Automate unit tests'],
     'Testing levels and techniques.', 'Testing chapter; test plan template.', 'Designing test cases for the booking rules.',
     'Assignment 03: implementation milestone (team).', 'Test planning session.'),
    ('Quality assurance', 'Code review, static analysis and quality measures that teams actually use.',
     ['Run a structured code review', 'Interpret quality metrics', 'Plan quality activities'],
     'Quality assurance and reviews.', 'Code review checklist.', 'Reviewing a pull request together.',
     'Review another team\'s code.', 'Quality retrospective.'),
    ('Deployment and DevOps', 'From laptop to users: builds, environments, deployment and monitoring.',
     ['Describe a delivery pipeline', 'Plan a deployment', 'Monitor a running service'],
     'Continuous delivery and operations.', 'DevOps chapter.', 'Writing a deployment plan.',
     'Assignment 04: testing and quality assurance.', 'Deployment rehearsal.'),
    ('Project evaluation', 'Measuring what the product achieved and preparing the final submission.',
     ['Evaluate a product against its goals', 'Prepare a project report', 'Reflect on team process'],
     'Evaluating software projects.', 'Report template.', 'Peer review of draft reports.',
     'Prepare the final project.', 'Final sprint review.'),
    ('Presentation and reflection', 'Demonstrate the product, reflect on learning, and close the project.',
     ['Present a product demo', 'Reflect on individual contribution', 'Hand over a project'],
     'Presenting technical work.', 'Presentation guide.', 'Rehearsal of final demos.',
     'Assignment 05: final software project (team) and demo.', 'Final presentation and retrospective.'),
]

OUTCOMES = ['LO1 Apply software engineering principles', 'LO2 Engineer and document requirements', 'LO3 Design a software architecture',
            'LO4 Work in an agile team', 'LO5 Test and assure quality', 'LO6 Communicate professionally', 'LO7 Reflect on practice']

ASSIGNMENTS = [  # key, title, week due, weight, max points, team?, outcomes, brief, deliverables, rubric
    ('a1', 'Assignment 01: Requirements Analysis', 3, 10, 20, False, 'LO2, LO6',
     'Interview notes from a fictional client are provided. Turn them into a requirements specification for your project.',
     'A requirements specification (PDF or text, max 6 pages): user stories with acceptance criteria, non-functional requirements, assumptions.',
     [('User stories', 8, 'Complete, INVEST-quality stories'), ('Acceptance criteria', 6, 'Measurable and testable'),
      ('Non-functional requirements', 4, 'Specific and justified'), ('Presentation', 2, 'Clear and well organised')]),
    ('a2', 'Assignment 02: System Architecture', 5, 15, 30, True, 'LO3, LO4',
     'Propose the architecture of your team\'s system and justify the main decisions.',
     'An architecture summary with a component diagram and at least two architecture decision records. One submission per team member, same document.',
     [('Architecture diagram', 10, 'Components and interfaces are clear'), ('Decisions', 12, 'Alternatives and trade-offs recorded'),
      ('Quality attributes', 6, 'Linked to requirements'), ('Presentation', 2, 'Readable and consistent')]),
    ('a3', 'Assignment 03: Implementation Milestone', 8, 15, 30, True, 'LO1, LO4',
     'Demonstrate a working vertical slice of your product with its code history.',
     'Repository link, a short demo video or screenshots, and a contribution statement.',
     [('Working feature', 12, 'Runs end to end'), ('Code quality', 8, 'Readable, reviewed'), ('Version control', 6, 'Branches, PRs, history'),
      ('Contribution statement', 4, 'Honest and specific')]),
    ('a4', 'Assignment 04: Testing and Quality Assurance', 10, 10, 20, False, 'LO5',
     'Write and run a test plan for one component of your team\'s product.',
     'A test plan, test cases and a short report of results and defects found.',
     [('Test plan', 6, 'Scope and approach'), ('Test cases', 8, 'Good coverage, clear oracles'), ('Results and defects', 6, 'Honest analysis')]),
    ('a5', 'Assignment 05: Final Software Project', 12, 25, 50, True, 'LO1-LO7',
     'Deliver the final product, its documentation and a team presentation.',
     'Final repository, project report, presentation slides and an individual reflection on your contribution.',
     [('Product', 20, 'Meets its goals'), ('Report', 15, 'Complete and evidence-based'), ('Presentation', 10, 'Clear demo'), ('Reflection', 5, 'Specific and honest')]),
]

FEEDBACK = {  # per assignment: excellent / good / satisfactory / marginal
    'a1': ['Your functional requirements are clearly organised and show a good understanding of stakeholder needs. Every acceptance criterion is measurable. Keep this standard for the architecture work.',
           'Your functional requirements are well organised. The acceptance criteria would benefit from more measurable conditions; review "fast" and "easy" before the next milestone.',
           'The user stories cover the main flows, but several are too broad. Split the booking story into smaller stories and add acceptance criteria to each.',
           'Several requirements describe solutions rather than needs, and non-functional requirements are missing. Please review the INVEST checklist and come to the consultation hour.'],
    'a2': ['The architecture diagram communicates the main services effectively and your decision records compare real alternatives. Excellent link to the quality attributes.',
           'The architecture diagram communicates the main services effectively. Consider documenting how errors and unavailable external services are handled.',
           'The components are named, but the interfaces between them are unclear. Add one sequence diagram for the main flow and justify the database choice.',
           'The submission describes technologies rather than an architecture. Start from your requirements and show which component meets which need.'],
    'a3': ['A clean, working vertical slice with a well-reviewed history. The contribution statement is specific.',
           'The feature works end to end. Some functions are long; split them and add tests before the next milestone.',
           'The demo works only with seeded data; handle the empty state and invalid input.',
           'The milestone is incomplete: the main flow does not run. Please talk to your TA this week.'],
    'a4': ['A thorough test plan with clear oracles and an honest defect analysis.',
           'Good coverage of the main rules. Add boundary cases for dates and capacity.',
           'The test cases repeat the happy path; use equivalence classes to find the edges.',
           'The plan lists tools but not what is tested or why. Revisit the testing lecture notes.'],
    'a5': ['An excellent final product and a candid report. Well done to the whole team.',
           'A solid product and a clear presentation; the report could show more evidence of evaluation.',
           'The product meets the core goals; documentation is thin in places.',
           'Several promised features are missing. The reflection is honest; use it to plan improvements.'],
}

REFLECTION_QUESTIONS = [
    {'id': 'learned', 'label': 'What I learned this week', 'type': 'long', 'help': 'one idea, in my own words', 'required': True},
    {'id': 'applied', 'label': 'Where I applied it in our project', 'type': 'long', 'help': '', 'required': True},
    {'id': 'team', 'label': 'How our team worked this week', 'type': 'long', 'help': '', 'required': True},
    {'id': 'next', 'label': 'What I will do differently next week', 'type': 'long', 'help': '', 'required': True},
]
LEARNED = ['how to turn stakeholder expectations into measurable acceptance criteria', 'why a team agreement saves arguments later',
           'how to read a sequence diagram before writing code', 'the difference between an architecture style and a technology',
           'how small pull requests make reviews faster', 'how equivalence classes reduce the number of test cases',
           'why we record architecture decisions', 'how to estimate tasks with story points', 'how cohesion and coupling affect change',
           'what a definition of done should contain', 'how a code review checklist catches defects early', 'how deployment pipelines work']
APPLIED = ['I rewrote two of our user stories so they can be tested', 'I drew the first version of our component diagram',
           'I set up the branch protection on our repository', 'I wrote the acceptance tests for the booking rules',
           'I led the sprint planning and split the large task', 'I reviewed two pull requests from teammates',
           'I documented the decision to use a relational database', 'I updated the backlog after the client feedback']
TEAMWORK = ['We met twice and kept the minutes short and clear.', 'Communication was slow this week; we agreed to reply within a day.',
            'We divided the work well, but integration took longer than planned.', 'Everyone attended the meeting and the actions were clear.',
            'Two members were busy with exams, so we re-planned the sprint.', 'We used the task board for every action item.']
NEXT = ['I will document assumptions and dependencies as I go.', 'I will ask for review earlier instead of at the end.',
        'I will write the test before the code for the next feature.', 'I will keep my tasks smaller so I can finish them in a day.',
        'I will prepare the agenda before our meeting.', 'I will check the acceptance criteria before I start coding.']
REFLECTION_FEEDBACK = ['Your reflection identifies the team\'s communication challenge well. Next time, include a specific example of how your contribution affected the outcome.',
                       'Clear and specific. The link between the lecture idea and your task is exactly what a reflection should show.',
                       'Good start. Say what you would change and why, not only what happened.',
                       'Thoughtful reflection. Consider what evidence would show that your change worked.']

PROJECTS = ['University Room Booking System', 'Smart Campus Navigation', 'Student Study Planner', 'Library Resource Management',
            'Campus Event Management', 'Laboratory Equipment Booking', 'Student Support Portal', 'University Lost and Found',
            'Academic Appointment Scheduler', 'Campus Sustainability Tracker', 'Collaborative Study Platform', 'Student Club Management',
            'Digital Portfolio Platform', 'Internship Application Tracker', 'Campus Transport Planner']
TEAM_SIZES = [4, 2, 4, 3, 4, 4, 3, 4, 4, 3, 4, 4, 4, 4, 3]       # 54 placed; Team 06 locked
LOCKED_TEAMS = ['Team 06']

MEETING_TITLES = ['Kick-off meeting', 'Sprint planning', 'Requirements review', 'Architecture review', 'Design review', 'Sprint review',
                  'Integration check', 'Test planning', 'Quality retrospective', 'Deployment rehearsal', 'Final sprint review']
DECISIONS = ['Use an interactive map for the main screen.', 'Prioritise accessible route information.', 'Finalise the requirements document this week.',
             'Adopt feature branches and two-person review.', 'Use PostgreSQL for persistence.', 'Move the notification feature to the next sprint.',
             'Write acceptance tests before merging.', 'Hold a 15-minute stand-up on Mondays and Thursdays.']
TASKS = ['Write initial user stories', 'Prepare the architecture diagram', 'Set up the repository and CI', 'Draft the test plan',
         'Implement the booking form', 'Review pull request for search', 'Update the project report', 'Prepare demo slides']

PEER_DIMENSIONS = [{'id': 'communication', 'label': 'Communication'}, {'id': 'collaboration', 'label': 'Collaboration'},
                   {'id': 'reliability', 'label': 'Reliability'}, {'id': 'problem', 'label': 'Problem-solving'},
                   {'id': 'technical', 'label': 'Technical contribution'}, {'id': 'conduct', 'label': 'Professional conduct'}]
PEER_COMMENTS = ['Always prepared for our meetings and kept the board up to date.', 'Strong technical work; could share progress earlier.',
                 'Helped everyone understand the requirements.', 'Reliable and calm under pressure.', 'Good ideas in design discussions.',
                 'Needs to reply to messages sooner, but the work was solid.']

ANNOUNCEMENTS = [  # week, title, body
    (1, 'Welcome to Software Engineering', 'Welcome! This semester you will build a real product in a team of four. Start with Week 1 and form your team in the team matrix.'),
    (1, 'Team formation is now open', 'Choose a free place in a team, or create one and invite classmates. Teams have up to four members.'),
    (2, 'Requirements assignment guidance', 'Assignment 01 asks for user stories with measurable acceptance criteria. See the INVEST checklist in Week 3.'),
    (3, 'Upcoming quiz reminder', 'Quiz 02 opens in Week 4. It covers agile development and requirements.'),
    (4, 'Architecture assessment clarification', 'For Assignment 02 each team member submits the same team document; marks are per person.'),
    (5, 'Peer feedback activity available', 'Please give feedback to each teammate by the end of Week 6. Your answers are anonymous to them.'),
    (6, 'Week 6 learning materials published', 'This week: software design and patterns. Bring your design to the tutorial review.'),
    (6, 'Project consultation schedule', 'Consultation hours are on Tuesday and Thursday afternoons. Book a slot with your TA.'),
    (9, 'Updated submission guidance', 'Assignment 04 can be submitted as text with an attached test plan.'),
]

DISCUSSIONS = [  # week, title, student question, replies [(who, text)], answered
    (3, 'Functional vs non-functional requirements?', 'Is "the page loads in two seconds" a functional requirement?',
     [('student', 'I think it is non-functional because it is about quality, not behaviour.'),
      ('faculty', 'Correct: it is a performance requirement (non-functional). Make it measurable: under what load, on which device?')], True),
    (1, 'Can we change teams later?', 'If our team has only two people, can someone join us later?',
     [('ta', 'Yes, while team formation is open anyone can take a free place in your team. After the deadline, ask your teacher.')], True),
    (5, 'Architecture diagram level of detail', 'How detailed should the component diagram be for Assignment 02?',
     [('faculty', 'Show the main components and their interfaces; one page is enough. Details belong in the decision records.')], True),
    (4, 'Quiz 02 availability', 'Is Quiz 02 open for the whole week?', [('ta', 'It opens Monday and closes Sunday at 23:59 (course time).')], True),
    (6, 'Project scope for the booking system', 'Should our booking system handle payments?',
     [('student', 'Our client interview did not mention payments.'), ('student', 'Maybe as a future feature?')], False),
    (8, 'Testing strategy for team projects', 'Do we need integration tests or only unit tests?',
     [('faculty', 'Both: unit tests for rules, a few integration tests for the main flow.')], True),
    (6, 'Design patterns in Python', 'Are design patterns still useful in Python?', [], False),
]


def q(qid, text, qtype='single', **kw):
    return dict(id=qid, question=text, type=qtype, points=kw.pop('points', 1), **kw)


QUIZZES = [  # week, title, questions
    (2, 'Quiz 01: Software Engineering Fundamentals', [
        q('q1', 'Which activity is part of software maintenance?', options=['Fixing a reported defect', 'Writing the first prototype', 'Interviewing users for a new product', 'Choosing the team name'], answer=0, explanation='Maintenance changes software after release, for example to fix defects.', co='CO1'),
        q('q2', 'Most of a typical system\'s lifetime cost is spent after its first release.', 'true_false', answer=True, explanation='Maintenance and evolution usually dominate lifetime cost.', co='CO1'),
        q('q3', 'Which are software quality attributes?', 'multiple', options=['Reliability', 'Usability', 'Font size', 'Maintainability'], answer=[0, 1, 3], explanation='Font size is a design detail, not a quality attribute.', co='CO1'),
        q('q4', 'Name the document that describes what a system must do (two words).', 'short_answer', accepted=['requirements specification', 'requirement specification', 'requirements document'], explanation='A requirements specification states what the system must do.', co='CO2'),
        q('q5', 'Match each role to its main responsibility.', 'matching', pairs=[['Product owner', 'Prioritises the backlog'], ['Developer', 'Builds the increment'], ['Tester', 'Finds defects']], explanation='Roles divide responsibility in a team.', co='CO4'),
        q('q6', 'Put the classic waterfall phases in order.', 'ordering', items=['Requirements', 'Design', 'Implementation', 'Testing'], explanation='Waterfall runs the phases in sequence.', co='CO1'),
        q('q7', 'Version control lets a team see ___ changed a file and ___ .', 'fill_blank', blanks=[['who'], ['when', 'why']], explanation='History records who changed what and when.', co='CO4'),
        q('q8', 'What is technical debt?', options=['Shortcuts that make future change harder', 'Money owed for software licences', 'The cost of cloud hosting', 'Unpaid overtime'], answer=0, explanation='Technical debt is the future cost of quick fixes.', co='CO1'),
        q('q9', 'An AI agent can replace the engineer\'s responsibility for the result.', 'true_false', answer=False, explanation='The engineer remains responsible for understanding and deciding.', co='CO7'),
        q('q10', 'Which practice helps a team integrate often?', options=['Continuous integration', 'Big-bang integration', 'Code freeze', 'Manual builds'], answer=0, explanation='CI merges and builds changes frequently.', co='CO4'),
    ]),
    (4, 'Quiz 02: Agile and Requirements', [
        q('q1', 'Who orders the product backlog in Scrum?', options=['The product owner', 'The scrum master', 'The developers', 'The customer\'s manager'], answer=0, explanation='The product owner is accountable for the backlog order.', co='CO4'),
        q('q2', 'A user story should be testable.', 'true_false', answer=True, explanation='The T in INVEST is Testable.', co='CO2'),
        q('q3', 'Which are non-functional requirements?', 'multiple', options=['The page loads in 2 s for 100 users', 'Users can book a room', 'Data is backed up daily', 'Users can cancel a booking'], answer=[0, 2], explanation='Performance and backup are quality requirements.', co='CO2'),
        q('q4', 'The time-box in which a Scrum team builds an increment is called a ___ .', 'fill_blank', blanks=[['sprint']], explanation='A sprint is the time-box.', co='CO4'),
        q('q5', 'Match the Scrum event to its purpose.', 'matching', pairs=[['Sprint planning', 'Choose the sprint goal and work'], ['Daily scrum', 'Inspect progress'], ['Retrospective', 'Improve the process']], explanation='Each event has one purpose.', co='CO4'),
        q('q6', 'Which acceptance criterion is measurable?', options=['Search returns results within 1 second', 'Search is fast', 'Search is user friendly', 'Search works well'], answer=0, explanation='Only the first can be tested objectively.', co='CO2'),
        q('q7', 'What does the I in INVEST stand for?', 'short_answer', accepted=['independent'], explanation='Stories should be independent.', co='CO2'),
        q('q8', 'Put a requirements process in order.', 'ordering', items=['Elicit', 'Analyse', 'Specify', 'Validate'], explanation='Elicit, analyse, specify, validate.', co='CO2'),
        q('q9', 'A team agreement is mainly about the code style.', 'true_false', answer=False, explanation='It covers how the team works: communication, meetings, decisions.', co='CO4'),
        q('q10', 'Explain in two sentences why stakeholders should validate requirements.', 'open', points=2, rubric='1 point: catches misunderstandings early; 1 point: shared understanding or cost of late change.', explanation='Validation avoids building the wrong thing.', co='CO2'),
    ]),
    (6, 'Quiz 03: Architecture and Design', [
        q('q1', 'Which style separates presentation, business logic and data?', options=['Layered architecture', 'Peer-to-peer', 'Pipe and filter', 'Event sourcing'], answer=0, explanation='Layers separate concerns.', co='CO3'),
        q('q2', 'High cohesion and low coupling make a design easier to change.', 'true_false', answer=True, explanation='Focused modules with few dependencies are easier to change.', co='CO3'),
        q('q3', 'Which belong in an architecture decision record?', 'multiple', options=['Context', 'Decision', 'Consequences', 'The developer\'s salary'], answer=[0, 1, 2], explanation='ADRs record context, decision and consequences.', co='CO3'),
        q('q4', 'Name the pattern that notifies many objects when one object changes.', 'short_answer', accepted=['observer', 'observer pattern', 'publish-subscribe', 'pub/sub'], explanation='Observer (publish-subscribe).', co='CO3'),
        q('q5', 'Match the SOLID principle to its meaning.', 'matching', pairs=[['Single responsibility', 'One reason to change'], ['Open/closed', 'Extend without modifying'], ['Dependency inversion', 'Depend on abstractions']], explanation='Three of the SOLID principles.', co='CO3'),
        q('q6', 'Which quality attribute does caching mainly improve?', options=['Performance', 'Security', 'Portability', 'Legal compliance'], answer=0, explanation='Caching reduces response time.', co='CO3'),
        q('q7', 'A ___ diagram shows messages between objects over time.', 'fill_blank', blanks=[['sequence']], explanation='Sequence diagrams show interactions over time.', co='CO3'),
        q('q8', 'Microservices are always better than a monolith.', 'true_false', answer=False, explanation='It depends on the team, scale and operations.', co='CO3'),
        q('q9', 'Put a design review in order.', 'ordering', items=['Share the design', 'Walk through the main flow', 'Record issues', 'Agree actions'], explanation='Prepare, walk through, record, agree.', co='CO6'),
        q('q10', 'Which change most reduces coupling between two modules?', options=['Communicate through an interface', 'Share global variables', 'Copy the code into both', 'Merge the modules'], answer=0, explanation='An interface hides the implementation.', co='CO3'),
    ]),
    (8, 'Quiz 04: Implementation and Testing', [
        q('q1', 'What does a unit test check?', options=['One small part in isolation', 'The whole system with users', 'Only the database', 'Network speed'], answer=0, explanation='Units are tested in isolation.', co='CO5'),
        q('q2', 'A pull request should be reviewed before it is merged.', 'true_false', answer=True, explanation='Review before merge catches defects early.', co='CO4'),
        q('q3', 'Which are good commit practices?', 'multiple', options=['Small, focused commits', 'Clear messages', 'Committing secrets', 'One commit per week'], answer=[0, 1], explanation='Never commit secrets; commit small and often.', co='CO4'),
        q('q4', 'Testing with input values at the edge of a valid range is called ___ value analysis.', 'fill_blank', blanks=[['boundary']], explanation='Boundary value analysis.', co='CO5'),
        q('q5', 'Match the test level to its focus.', 'matching', pairs=[['Unit', 'A single function or class'], ['Integration', 'Components working together'], ['Acceptance', 'User needs are met']], explanation='Levels of testing.', co='CO5'),
        q('q6', 'Which branching approach suits a small team?', options=['Short-lived feature branches', 'One branch per year', 'No version control', 'Emailing zip files'], answer=0, explanation='Short-lived branches integrate often.', co='CO4'),
        q('q7', 'What do we call a test that checks old features still work after a change?', 'short_answer', accepted=['regression test', 'regression testing', 'regression'], explanation='Regression tests.', co='CO5'),
        q('q8', 'Put test-driven development steps in order.', 'ordering', items=['Write a failing test', 'Make it pass', 'Refactor'], explanation='Red, green, refactor.', co='CO5'),
        q('q9', 'One hundred percent code coverage proves the software has no defects.', 'true_false', answer=False, explanation='Coverage shows what ran, not that it is correct.', co='CO5'),
        q('q10', 'Which is the best oracle for a test?', options=['An expected result stated before running', 'Whatever the program prints', 'The developer\'s memory', 'A random value'], answer=0, explanation='The expected result must be known in advance.', co='CO5'),
    ]),
    (10, 'Quiz 05: Software Quality', [
        q('q1', 'What is static analysis?', options=['Checking code without running it', 'Testing with users', 'Load testing', 'Pair programming'], answer=0, explanation='Static analysis inspects code without executing it.', co='CO5'),
        q('q2', 'Code review also spreads knowledge in the team.', 'true_false', answer=True, explanation='Reviews share knowledge as well as find defects.', co='CO6'),
        q('q3', 'Which are quality metrics?', 'multiple', options=['Defect density', 'Cyclomatic complexity', 'Office temperature', 'Test pass rate'], answer=[0, 1, 3], explanation='Temperature is not a software metric.', co='CO5'),
        q('q4', 'A list of items a reviewer checks every time is a review ___ .', 'fill_blank', blanks=[['checklist']], explanation='Checklists make reviews consistent.', co='CO5'),
        q('q5', 'Match the activity to quality assurance or quality control.', 'matching', pairs=[['Defining coding standards', 'Assurance'], ['Running the tests', 'Control']], explanation='QA prevents, QC detects.', co='CO5'),
        q('q6', 'Which review comment is most useful?', options=['This loop can be replaced by a set lookup; see line 42', 'Bad code', 'I would do it differently', 'OK'], answer=0, explanation='Specific, actionable comments help.', co='CO6'),
        q('q7', 'Name the metric for the number of independent paths through code.', 'short_answer', accepted=['cyclomatic complexity', 'mccabe complexity'], explanation='Cyclomatic complexity.', co='CO5'),
        q('q8', 'Put a defect\'s life in order.', 'ordering', items=['Reported', 'Triaged', 'Fixed', 'Verified'], explanation='Report, triage, fix, verify.', co='CO5'),
        q('q9', 'Quality is only the testers\' job.', 'true_false', answer=False, explanation='Quality is everyone\'s responsibility.', co='CO6'),
        q('q10', 'Which activity finds defects earliest?', options=['Requirements review', 'Production monitoring', 'User complaints', 'Final acceptance test'], answer=0, explanation='Reviews early in the life cycle are cheapest.', co='CO5'),
    ]),
    (12, 'Quiz 06: Comprehensive Review', [
        q('q1', 'Which artefact lists the work a Scrum team has not yet done?', options=['Product backlog', 'Burndown chart', 'Release notes', 'Test report'], answer=0, explanation='The product backlog.', co='CO4'),
        q('q2', 'Architecture decisions should record the alternatives considered.', 'true_false', answer=True, explanation='Alternatives explain the decision.', co='CO3'),
        q('q3', 'Which help a deployment go smoothly?', 'multiple', options=['An automated pipeline', 'A rollback plan', 'Deploying untested code on Friday night', 'Monitoring'], answer=[0, 1, 3], explanation='Automation, rollback and monitoring reduce risk.', co='CO5'),
        q('q4', 'A short meeting to inspect progress every day is the daily ___ .', 'fill_blank', blanks=[['scrum', 'stand-up', 'standup']], explanation='The daily scrum (stand-up).', co='CO4'),
        q('q5', 'Match the document to its purpose.', 'matching', pairs=[['Requirements specification', 'What to build'], ['Architecture summary', 'How it is structured'], ['Test plan', 'How it is verified']], explanation='Each document answers one question.', co='CO6'),
        q('q6', 'What makes a reflection useful?', options=['A specific example and what you will change', 'A list of tools used', 'The number of hours worked', 'Praise for the course'], answer=0, explanation='Specific examples and next steps.', co='CO7'),
        q('q7', 'What do we call delivering software to users frequently and safely?', 'short_answer', accepted=['continuous delivery', 'continuous deployment', 'cd'], explanation='Continuous delivery.', co='CO5'),
        q('q8', 'Put the project phases of this course in order.', 'ordering', items=['Requirements', 'Architecture', 'Implementation', 'Testing', 'Final project'], explanation='The order of the assignments.', co='CO1'),
        q('q9', 'Peer feedback should judge the person, not the work.', 'true_false', answer=False, explanation='Feedback is about behaviour and work.', co='CO6'),
        q('q10', 'Describe one thing you would do differently in your next team project and why.', 'open', points=2, rubric='1 point: a concrete change; 1 point: a reason grounded in this project.', explanation='Reflection on practice.', co='CO7'),
    ]),
]


# 2.12.13: one practice set for the recording journeys (Week 6: architecture and design); unlimited tries, answers shown at once
PRACTICE = (6, 'Practice set: Architecture and Design', [
    q('p1', 'Which diagram shows the main parts of a system and how they talk to each other?', options=['A component diagram', 'A Gantt chart', 'A burndown chart', 'A use-case narrative'], answer=0, explanation='A component (or container) diagram shows the building blocks and their interfaces.', co='CO3'),
    q('p2', 'What does an architecture decision record (ADR) capture?', options=['The decision, its context and its consequences', 'The meeting attendance', 'The list of open defects', 'The final grade of the project'], answer=0, explanation='An ADR records one decision with the context that led to it and what follows from it, so later readers understand why.', co='CO3'),
    q('p3', 'A layered architecture lets the presentation layer call the database directly.', 'true_false', answer=False, explanation='Each layer talks only to the layer below it; skipping layers couples the user interface to storage details.', co='CO3'),
    q('p4', 'Which are quality attributes an architecture should address?', 'multiple', options=['Availability', 'Performance', 'Team name', 'Security'], answer=[0, 1, 3], explanation='Quality attributes describe how well the system works; the team name is not one.', co='CO3'),
    q('p5', 'Which pattern decouples a sender from the objects that react to an event?', options=['Observer', 'Singleton', 'Big ball of mud', 'God object'], answer=0, explanation='In Observer, subscribers register for events, so the sender does not need to know them.', co='CO4'),
])
