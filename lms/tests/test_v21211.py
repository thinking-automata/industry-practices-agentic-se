"""LMS 2.12.11: assignment descriptions, text rubrics and quiz explanations are rendered as Markdown, safely.

Found while recording the demo: Assignment 01 showed literal **bold** and | pipe | table rows. Teacher text now renders
(bold, lists, tables, links, line breaks) with raw HTML switched off and only safe link addresses.
"""
from app import textmd
from app.models import Task
from conftest import make_user

DESC = """**Learning outcomes**
- CO1: elicit requirements
- CO2: write user stories

**Deliverable**: a 4-page report.
Second line of the same paragraph.

| Criterion | Marks | What earns full marks |
|---|---|---|
| Stakeholders | 4 | All named, with needs |
"""


def test_markdown_renders_bold_lists_tables_and_line_breaks():
    out = str(textmd.render(DESC))
    assert '<strong>Learning outcomes</strong>' in out and '<li>CO1: elicit requirements</li>' in out
    assert '<table>' in out and '<th>Criterion</th>' in out and '<td>Stakeholders</td>' in out
    assert '**' not in out and '|---' not in out
    assert 'report.<br' in out                                   # single line breaks kept, as with pre-wrap
    assert str(textmd.render('')) == '' and str(textmd.render(None)) == ''


def test_raw_html_and_unsafe_links_are_neutralised():
    bad = ('<script>alert(1)</script>\n\n<img src=x onerror=alert(2)>\n\n[a](javascript:alert(3)) [b](JaVaScRiPt:alert(4)) '
           '[c](data:text/html,hi) [d](//evil.example/x) [e](&#106;avascript:alert(5)) [f](java\tscript:alert(6))\n\n![i](javascript:alert(7))')
    out = str(textmd.render(bad))
    assert '<script' not in out and '<img src=x' not in out and 'onerror=alert(2)>' not in out
    assert '&lt;script&gt;' in out                               # shown as text
    assert 'javascript:' not in out.lower() and 'data:text' not in out and '//evil' not in out
    assert out.count('href="#"') == 6 and 'src="#"' in out
    good = str(textmd.render('[site](https://example.org/a?b=1&c=2) [page](/student) [mail](mailto:t@example.org) [top](#x)'))
    assert 'href="https://example.org/a?b=1&amp;c=2" rel="noopener nofollow"' in good
    assert 'href="/student"' in good and 'href="mailto:t@example.org"' in good and 'href="#x"' in good


def test_student_and_teacher_pages_render_the_description_and_rubric(db, login):
    t = Task(course_id=1, title='Assignment 01: Requirements Analysis', description=DESC, rubric='**Clarity** (4)\n- concise\n- complete', week=1)
    db.add(t)
    db.commit()
    make_user(db, 'stud')
    page = login('stud').get(f'/student/task/{t.id}').text
    assert '<strong>Learning outcomes</strong>' in page and '<th>Criterion</th>' in page and '**Learning' not in page
    assert '<strong>Clarity</strong>' in page and '<li>concise</li>' in page
    make_user(db, 'teach', role='faculty')
    tpage = login('teach').get(f'/teacher/task/{t.id}').text
    assert '<strong>Learning outcomes</strong>' in tpage and '<th>Criterion</th>' in tpage
    assert 'Markdown works here' in login('teach').get('/teacher/tasks').text


def test_rubric_rows_without_a_header_still_render_as_a_table():
    out = str(textmd.render('| User stories | 8 | INVEST-quality |\n| Acceptance criteria | 6 | Testable |'))
    assert '<table>' in out and '<td>User stories</td>' in out and '| User' not in out
    assert '<th></th>' in out                                    # the empty header, hidden by CSS
    full = str(textmd.render('| A | B |\n|---|---|\n| 1 | 2 |'))
    assert '<th>A</th>' in full and '<th></th>' not in full
