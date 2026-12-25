"""2.11.5: Noto Sans Bengali (OFL), self-hosted for pages and emails, and embedded in the course-plan PDF with shaping."""
import os
import re

from sqlalchemy import select

from app.models import Course

FONTS = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'app', 'static', 'fonts')


def test_font_files_licence_and_lazy_loading():
    for f in ('noto-sans-bengali-400.woff2', 'noto-sans-bengali-600.woff2'):
        assert 10000 < os.path.getsize(os.path.join(FONTS, f)) < 60000, f                     # small subsets
    assert 'SIL Open Font License' in open(os.path.join(FONTS, 'OFL-NotoSansBengali.txt'), encoding='utf-8').read()
    css = open(os.path.join(FONTS, '..', 'style.css'), encoding='utf-8').read()
    faces = re.findall(r"@font-face\{font-family:'Noto Sans Bengali'[^}]*\}", css)
    assert len(faces) == 2 and all('unicode-range:U+0980-09FF' in f and 'font-display:swap' in f for f in faces)
    assert 'var(--sans)' in css.split('} body{', 1)[1].split('}', 1)[0] and '"Noto Sans Bengali"' in css.split('--sans:', 1)[1].split(';', 1)[0]   # 2.13.2: one sans token


def test_email_layout_has_the_web_font(db):
    from app import ctx, mailer
    c = db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE'))
    with ctx.using(c.id):
        html = mailer.build('x@example.org', 's', 'test', who='Admin').get_body(('html',)).get_content()
    assert '/static/fonts/noto-sans-bengali-400.woff2' in html and "'Noto Sans Bengali'" in html


def test_course_plan_pdf_embeds_bengali(db):
    from app import courseplan
    import uharfbuzz  # noqa: F401  (installed: shaping is on)
    c = db.scalar(select(Course).where(Course.code == 'CSE-AgenticSE'))
    c.settings = dict(c.settings or {}, insights={'description': 'এই Course-এ শিক্ষার্থীরা বাস্তব সমস্যা নিয়ে কাজ করে। ক্ষ্ম ত্র জ্ঞ'})
    db.commit()
    pdf = courseplan.build(db, c.id)
    assert pdf[:5] == b'%PDF-' and b'NotoBengali' in pdf or b'NotoSansBengali' in pdf
