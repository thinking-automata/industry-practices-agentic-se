"""2.8.1: the sentences the LMS writes into emails (reminders, digest) are Bangla with English key terms, not English only."""
from app import digest


def _bangla(s):
    return any('ঀ' <= ch <= '৿' for ch in s)


def test_reminder_template_bolds_key_parts_safely(db):
    from app import mailer
    msg = mailer.build('x@example.org', 's', 'reminder', title='Gate 1', path='/student', course='CSE-AgenticSE',
                       text='আপনার Team এখনো **Gate 1 <b>x</b>** Submit করেনি।')
    html = msg.get_body(('html',)).get_content()
    text = msg.get_body(('plain',)).get_content()
    assert '<b>Gate 1 &lt;b&gt;x&lt;/b&gt;</b>' in html and '**' not in text and 'Gate 1 <b>x</b>' in text


def test_digest_summary_and_reasons_are_bilingual():
    head = [('Active students', 12), ('Quiz attempts', 30), ('Practice attempts', 7), ('New submissions', 4), ('To grade', 2), ('At risk', 1)]
    s = digest.plain_summary(head, [{'name': 'Rahim'}])
    assert _bangla(s) and '12' in s and 'Quiz attempt' in s and 'Grading' in s and 'Rahim' in s
    assert digest.bn_reason('3 assignments missing after the deadline') == 'Deadline-এর পরেও 3টি Assignment জমা হয়নি'
    assert digest.bn_reason('low graded quiz: Week 1 40%').endswith('Week 1 40%') and _bangla(digest.bn_reason('has never logged in'))


def test_form_and_peer_reminders_use_bilingual_email_text():
    import inspect
    from app import automation
    src = inspect.getsource(automation.run) + inspect.getsource(automation.remind_unassigned)
    assert src.count('email_text=') == 3 and 'Submit করেনি' in src and 'Feedback এখনো দেওয়া হয়নি' in src
