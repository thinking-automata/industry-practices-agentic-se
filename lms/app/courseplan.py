"""2.10: the course plan as a PDF, in a standard, modern layout, built only from what the course holds in the LMS (identity,
teaching team, course information, structure and week plans, weighting, assessments and rubric). Teachers download it at any
time; students download it once a teacher publishes it (course setting 'plan_published')."""
import os
import re

from sqlalchemy import select

from . import settings
from .exports import FONT_DIRS
from .models import Course, CourseMember, Task, User

NAVY, INK, MUTED, LINE, BAND = (31, 47, 77), (20, 33, 58), (91, 101, 117), (214, 217, 222), (238, 241, 245)
STATIC = os.path.join(os.path.dirname(__file__), 'static')


def _rubric_rows(md):
    rows = []
    for line in (md or '').splitlines():
        cells = [c.strip() for c in line.strip().strip('|').split('|')]
        if len(cells) >= 2 and not set(''.join(cells)) <= set('-: ') and cells[0].lower() != 'criterion':
            rows.append(cells)
    return rows


def build(db, course_id):
    from fpdf import FPDF
    from fpdf.fonts import FontFace
    from .web import now_local
    c = db.get(Course, course_id)
    s = c.settings or {}
    ins = s.get('insights') or {}
    st = s.get('structure') or {}
    unit = st.get('unit') or 'Week'
    n = int((s.get('calendar') or {}).get('weeks') or 14)
    wc = s.get('week_content') or {}
    weights = settings.course_value(c, 'weights')
    staff = list(db.execute(select(User, CourseMember.role).join(CourseMember, CourseMember.user_id == User.id)
                            .where(CourseMember.course_id == c.id, CourseMember.role.in_(('faculty', 'ta')), CourseMember.active.is_(True),
                                   User.is_preview.is_(False)).order_by(CourseMember.role, User.full_name)).all())
    tasks = list(db.scalars(select(Task).where(Task.course_id == c.id, Task.active.is_(True)).order_by(Task.week, Task.id)))

    class Plan(FPDF):
        def footer(self):
            self.set_y(-12)
            self.set_font(font, '', 8)
            self.set_text_color(*MUTED)
            self.cell(0, 6, f'{c.code} · Course plan · generated {now_local():%d %b %Y} · Orangebd LMS', align='L')
            self.cell(0, 6, f'Page {self.page_no()} of {{nb}}', align='R')

    pdf = Plan(format='A4')
    font = 'Helvetica'
    for d in FONT_DIRS:
        if os.path.exists(os.path.join(d, 'DejaVuSans.ttf')):
            pdf.add_font('DejaVu', '', os.path.join(d, 'DejaVuSans.ttf'))
            pdf.add_font('DejaVu', 'B', os.path.join(d, 'DejaVuSans-Bold.ttf'))
            font = 'DejaVu'
            break

    # 2.11.5: Bangla in the plan (Noto Sans Bengali as a fallback font, shaped with HarfBuzz when uharfbuzz is installed)
    nb = os.path.join(STATIC, 'fonts', 'NotoSansBengali-Regular.ttf')
    if font == 'DejaVu' and os.path.exists(nb):
        try:
            pdf.add_font('NotoBengali', '', nb)
            pdf.add_font('NotoBengali', 'B', os.path.join(STATIC, 'fonts', 'NotoSansBengali-SemiBold.ttf'))
            pdf.set_fallback_fonts(['NotoBengali'], exact_match=False)
            try:
                import uharfbuzz  # noqa: F401
                pdf.set_text_shaping(True)
            except ImportError:
                pass
        except Exception:
            pass

    def txt(v):
        v = str(v if v is not None else '')
        return v if font == 'DejaVu' else v.encode('latin-1', 'replace').decode('latin-1')
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(True, 18)
    pdf.set_margins(16, 14, 16)
    pdf.add_page()
    # title band with both logos
    pdf.set_fill_color(*NAVY)
    pdf.rect(0, 0, 210, 46, 'F')
    pdf.set_fill_color(255, 255, 255)
    pdf.rect(14, 6, 42, 13, 'F', round_corners=True, corner_radius=2)       # white tiles keep both logos readable on navy
    pdf.rect(174, 4, 22, 20, 'F', round_corners=True, corner_radius=2)
    for name, x, y, h in (('orangebd-logo.png', 17, 8.5, 8), ('mbstu-logo.png', 176.5, 5.5, 17)):
        p = os.path.join(STATIC, name)
        if os.path.exists(p):
            try:
                pdf.image(p, x=x, y=y, h=h)
            except Exception:
                pass
    pdf.set_xy(16, 22)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font(font, 'B', 17)
    pdf.multi_cell(150, 7.5, txt(c.title), new_x='LMARGIN', new_y='NEXT', align='L')
    pdf.set_font(font, '', 10)
    pdf.set_text_color(201, 211, 227)
    pdf.set_x(16)
    pdf.cell(0, 6, txt(f'{c.code} · Course plan · {c.term.name if c.term else ""}'), new_x='LMARGIN', new_y='NEXT')
    pdf.set_y(52)

    def h2(t):
        pdf.ln(3)
        pdf.set_font(font, 'B', 12.5)
        pdf.set_text_color(*NAVY)
        pdf.cell(0, 7, txt(t), new_x='LMARGIN', new_y='NEXT')
        pdf.set_draw_color(*LINE)
        pdf.line(16, pdf.get_y(), 194, pdf.get_y())
        pdf.ln(2)

    def para(t, size=9.5, color=INK, gap=1.5):
        pdf.set_font(font, '', size)
        pdf.set_text_color(*color)
        for chunk in str(t or '').split('\n\n'):
            if chunk.strip():
                pdf.multi_cell(0, size * 0.52, txt(chunk.strip()), new_x='LMARGIN', new_y='NEXT', align='L')
                pdf.ln(gap)

    def table(head, rows, widths, size=8.5):
        pdf.set_fill_color(246, 247, 249)                              # the zebra rows use the current fill colour
        pdf.set_font(font, '', size)
        pdf.set_text_color(*INK)
        pdf.set_draw_color(*LINE)
        with pdf.table(col_widths=widths, text_align='LEFT', line_height=size * 0.55, padding=1.4, borders_layout='HORIZONTAL_LINES',
                       headings_style=FontFace(emphasis='BOLD', color=NAVY, fill_color=BAND), cell_fill_color=(246, 247, 249),
                       cell_fill_mode='ROWS') as t:
            r = t.row()
            for h in head:
                r.cell(txt(h))
            for row in rows:
                r = t.row()
                for v in row:
                    r.cell(txt(v))
        pdf.ln(2)

    # 1. course information at a glance
    h2('1. Course information')
    info = [('Course code', c.code), ('Course title', c.title), ('Department', c.department or ''), ('Institution', c.institution or ''),
            ('Term', (c.term.name if c.term else '') + (f' ({c.term.start:%d %b %Y} to {c.term.end:%d %b %Y})' if c.term and c.term.start and c.term.end else ' (dates to be announced)')),
            ('Structure', f'{n} {unit.lower()}s' + (f'; streams: {", ".join(st.get("streams") or [])}' if st.get('streams') else '')),
            ('Partner', s.get('partner') or '')]
    info += [('Teaching team', '; '.join(f'{u.full_name} ({"Teacher" if r == "faculty" else "Teaching assistant"})' for u, r in staff))] if staff else []
    table(['Item', 'Detail'], [(k, v) for k, v in info if v], (38, 140))
    if ins.get('description'):
        h2('2. Course description')
        para(ins['description'])
    from . import copo as _copo                                        # 2.16.1: the structured COs, POs and matrix
    cp = _copo.get(db, c)
    if cp['cos']:
        h2('3. Course outcomes and programme outcomes')
        chk = _copo.checked_by(db, c, cp)
        rows = []
        for x in cp['cos']:
            row = cp['map'].get(x['code']) or {}
            rows.append((x['code'], x['text'], ', '.join(p['code'] for p in cp['pos'] if row.get(p['code'])), '; '.join(chk.get(x['code']) or [])))
        table(['CO', 'On completion, students can…', 'PO', 'Assessed in'], rows, (14, 100, 28, 36))
        used = [p for p in cp['pos'] if any((cp['map'].get(x['code']) or {}).get(p['code']) for x in cp['cos'])]
        if used:
            pdf.ln(2)
            if pdf.get_y() + 16 + 6 * (len(cp['cos']) + 1) > pdf.h - 22:      # 2.16.2: the label and the matrix stay on one page
                pdf.add_page()
            para('CO–PO matrix (3 high, 2 medium, 1 low):', 9, INK, 0.5)
            w = min(14.0, 164 / len(used))
            table(['CO'] + [p['code'] for p in used],
                  [[x['code']] + [str((cp['map'].get(x['code']) or {}).get(p['code']) or '') for p in used] for x in cp['cos']],
                  (14,) + (w,) * len(used))
            para('; '.join(f'{p["code"]} {p["text"]}' for p in used if p.get('text')), 7.5, MUTED)
        tail = (ins.get('co_po') or '').split('\n\n', 1)
        if len(tail) > 1:
            para(tail[1], 8, MUTED)
    if ins.get('syllabus'):
        h2('4. Syllabus and organisation')
        para(ins['syllabus'], 9)
    h2(f'5. {unit}-by-{unit.lower()} plan')
    rows = []
    for w in range(1, n + 1):
        d = wc.get(str(w)) or {}
        title = (st.get('titles') or {}).get(str(w)) or d.get('title') or ''
        a = re.sub(r'^Stream A \([^)]*\):\s*', '', d.get('lecture') or '')
        b = re.sub(r'^Stream B lab \([^)]*\):\s*', '', d.get('practical') or '')
        rows.append((str(w), title + (' (outline)' if d.get('outline') else ''), a, b, d.get('team') or ''))
    table([unit[:2] + '.' if len(unit) > 4 else unit, 'Topic', 'Stream A / lecture', 'Stream B / lab', 'Deliverable'], rows, (12, 32, 57, 41, 36), 7.6)
    h2('6. Assessment')
    due = {t.category: t for t in tasks}
    arows = []
    for w in weights:
        t = due.get(w['key'])
        when = (f'{unit} {t.week}' if t and t.week else 'ongoing') if t else '–'
        if t and t.due_at:
            from .web import fmt_dt
            when += f' · {fmt_dt(t.due_at)}'
        arows.append((w['label'], f'{w["weight"]:g}%', when))
    table(['Component', 'Weight', 'When'], arows, (110, 22, 46))
    rub = next((t.rubric for t in tasks if t.rubric), None)
    if rub and _rubric_rows(rub):
        h2('7. Gate rubric (applied to each gate)')
        table(['Criterion', 'Excellent (85–100%)', 'Acceptable (60–84%)', 'Weak (0–59%)'], _rubric_rows(rub), (36, 54, 46, 42), 7.8)
    sec = 8
    for key, title in (('schedule', 'Schedule and weekly rhythm'), ('policies', 'Course policies'), ('reading', 'Reading list')):
        if ins.get(key):
            h2(f'{sec}. {title}')
            para(ins[key], 8.8 if key != 'schedule' else 8.4)
            sec += 1
    return bytes(pdf.output())
