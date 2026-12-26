"""2.15.3 (found while recording videos v3): the assistants send content questions to the model.

- Built-in answers catch only clear questions about one's own deadlines and to-dos; a question about course content goes to
  the model even when it contains first, next, team, assignment, notify or status.
- The teacher's to-do answer is in the language the question was asked in.
- The chat prompt lets the model explain a general concept instead of refusing; course facts still come only from the LMS.
- When the model gives no usable answer the assistant says so, instead of "I cannot answer that from the LMS".
- AI settings: Test connection stores the free models it verified, so the Model field never says none could be verified.
"""
import pytest
from sqlalchemy import select

from test_v24 import demo, switch  # noqa: F401
from test_v25 import FREE, as_alex, connect, net  # noqa: F401
from app.assist import answers as A, prompts
from app.models import AIConnection, AIMessage, User

CONTENT = ['What does the C4 model show for our first assignment?',
           'How do I draw a C4 container diagram for my team project?',
           'Suggest three discussion questions about the C4 model for next week.',
           'How does notify work in the observer pattern?',
           'Explain the status of a pull request in code review.',
           'C4 মডেল সহজ বাংলায় বুঝিয়ে দাও।',
           'অবজার্ভার প্যাটার্ন কাকে বলে?']
TASKS = [('What is due this week?', 'week'), ('What should I do first?', 'next'), ('এই সপ্তাহে কী জমা দিতে হবে?', 'week'),
         ('How much time should I allocate today?', 'workload'), ('Which assignments are overdue?', 'week'),
         ('What are my team action items?', 'team')]


@pytest.mark.parametrize('q', CONTENT)
def test_content_questions_are_not_builtin(q):
    assert A.is_content(q) and A.intent(q) is None


@pytest.mark.parametrize('q, it', TASKS)
def test_deadline_and_todo_questions_stay_builtin(q, it):
    assert not A.is_content(q) and A.intent(q) == it


def test_chat_prompt_explains_concepts_and_keeps_course_facts_from_the_lms():
    system, _ = prompts.compose('chat', 'STUDENT', {'question': 'x', 'sources': []}, {}, 'x', 'bn')
    assert 'general knowledge' in system and 'Never state anything about this course' in system
    assert 'using only CONTEXT' not in system and prompts.VERSION == 'prompts-2.15.3'


def _last(db, uid):
    db.expire_all()
    return db.scalars(select(AIMessage).where(AIMessage.user_id == uid, AIMessage.role == 'assistant').order_by(AIMessage.id.desc())).first()


@pytest.mark.parametrize('q', ['What does the C4 model show for our first assignment?', 'C4 মডেল সহজ বাংলায় বুঝিয়ে দাও।'])
def test_student_content_question_goes_to_the_ai(db, demo, login, net, q):
    a, alex = as_alex(login, db)
    connect(a)
    net.reply = {'answer': 'C4 shows a system at context, container, component and code level.', 'sourceIds': [], 'uncertain': False}
    a.get('/assistant')
    a.post('/assistant/ask', {'q': q})
    m = _last(db, alex.id)
    assert m.source == 'ai' and 'context, container' in m.text and len(net.inference()) == 1


def test_student_deadline_question_stays_builtin_with_ai_connected(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    a.get('/assistant')
    a.post('/assistant/ask', {'q': 'What is due this week?'})
    assert _last(db, alex.id).source == 'builtin' and net.inference() == []


def test_failed_ai_answer_is_not_the_lms_cannot_answer_reply(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    net.reply = {'answer': 'It has 17 layers.', 'sourceIds': [], 'uncertain': False}      # an invented number fails validation
    a.get('/assistant')
    a.post('/assistant/ask', {'q': 'অবজার্ভার প্যাটার্ন কাকে বলে?'})
    t = _last(db, alex.id).text
    assert 'LMS-এর তথ্য থেকে উত্তর দিতে পারছি না' not in t and 'AI' in t


def test_teacher_content_request_goes_to_the_ai_and_todo_is_in_english(db, demo, login, net):
    from test_v24 import presenter
    a = presenter(login, db)
    switch(a, db, 'coordinator@demo.example')
    coord = db.query(User).filter_by(email='coordinator@demo.example').one()
    connect(a)
    net.reply = {'answer': '1. How does the observer pattern decouple a subject from its observers?', 'sourceIds': [], 'uncertain': False}
    a.get('/assistant')
    a.post('/assistant/ask', {'q': 'Suggest three discussion questions about the observer pattern for next week.'})
    assert _last(db, coord.id).source == 'ai'
    a.post('/assistant/ask', {'q': 'What needs my attention today?'})
    m = _last(db, coord.id)
    assert m.source == 'builtin' and not any('ঀ' <= ch <= '৿' for ch in m.text) and 'attention' in m.text


def test_model_field_lists_the_models_the_test_verified(db, demo, login, net):
    a, alex = as_alex(login, db)
    connect(a)
    c = db.query(AIConnection).filter_by(user_id=alex.id).one()
    c.price = {'quota': None}                     # a connection saved without its model list (as the demo personas had)
    c.model, c.status = 'auto', 'connected'
    db.commit()
    page = a.get('/assistant/settings').text
    assert 'No free model could be verified' not in page and 'Test connection' in page
    r = a.post('/assistant/settings/test', follow_redirects=True)
    assert 'free models available' in r.text
    page = a.get('/assistant/settings').text
    assert 'No free model could be verified' not in page and f'value="{FREE}"' in page
