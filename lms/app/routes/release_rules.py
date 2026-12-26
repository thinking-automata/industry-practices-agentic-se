"""2.19.0: Teacher › Release rules: open an item only when its conditions hold (AND), and see who has it open."""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import policy, release
from ..ctx import course_id as cid
from ..db import get_db
from ..models import CourseResource, FormTemplate, Quiz, ReleaseRule, Task, User, now
from ..security import audit, csrf_protect, flash, require_staff
from ..web import parse_local, render

router = APIRouter(prefix='/teacher', dependencies=[Depends(csrf_protect)])
ROWS = 3


def _items(db):
    """{'quiz': [(id, title)], 'task': [...], 'week': [...], 'form': [...], 'resource': [...]} of this course."""
    c = cid()
    return {'quiz': [(q.id, q.title) for q in db.scalars(select(Quiz).where(Quiz.course_id == c, Quiz.present.is_(True)).order_by(Quiz.week, Quiz.id))],
            'task': [(t.id, t.title) for t in db.scalars(select(Task).where(Task.course_id == c, Task.active.is_(True)).order_by(Task.week, Task.id))],
            'week': [(w, policy.unit_label(w)) for w in range(1, policy.n_units() + 1)],
            'form': [(f.id, f.title) for f in db.scalars(select(FormTemplate).where(FormTemplate.course_id == c).order_by(FormTemplate.id))],
            'resource': [(r.id, f'{policy.unit_label(r.week)}: {r.title}') for r in db.scalars(select(CourseResource).where(
                CourseResource.course_id == c, CourseResource.active.is_(True)).order_by(CourseResource.week, CourseResource.position))]}


@router.get('/release')
def page(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    studs = list(db.scalars(select(User).where(User.class_member(), User.active.is_(True)).order_by(User.full_name)))
    rows = []
    for r in db.scalars(select(ReleaseRule).where(ReleaseRule.course_id == cid()).order_by(ReleaseRule.id)):
        yes, no = release.unlocked(db, r, studs)
        rows.append((r, release.title_of(db, r.item_kind, r.item_id), release.describe(db, r), yes, no))
    from .. import teams
    return render(request, 'teacher/release.html', user=user, rows=rows, items=_items(db), kinds=release.KINDS, done_kinds=release.DONE_KINDS,
                  teams=teams.names(db), n=ROWS, total=len(studs))


@router.post('/release')
async def save(request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    form = await request.form()
    items = _items(db)
    try:
        kind, oid = str(form.get('item') or '').split(':')
        oid = int(oid)
        assert kind in release.KINDS and oid in {i for i, _ in items[kind]}
    except (ValueError, AssertionError):
        return _back(request, 'Choose the item that the rule opens.', 'error')
    conds, problems = [], []
    for i in range(ROWS):
        ty = form.get(f'type_{i}') or ''
        if not ty:
            continue
        if ty in ('done', 'score'):
            try:
                k, t = str(form.get(f'target_{i}') or '').split(':')
                t = int(t)
                assert k in (release.DONE_KINDS if ty == 'done' else ('quiz', 'task')) and t in {x for x, _ in items[k]}
                assert (k, t) != (kind, oid)
            except (ValueError, AssertionError):
                problems.append(f'Condition {i + 1}: choose another item' + (' (a quiz or an assignment for a score)' if ty == 'score' else '') + '.')
                continue
            c = {'type': ty, 'kind': k, 'id': t}
            if ty == 'score':
                try:
                    c['min'] = float(form.get(f'min_{i}') or '')
                    assert 0 < c['min'] <= 100
                except (ValueError, AssertionError):
                    problems.append(f'Condition {i + 1}: the minimum score must be 1 to 100%.')
                    continue
            conds.append(c)
        elif ty == 'date':
            d = parse_local(form.get(f'date_{i}') or '')
            if not d:
                problems.append(f'Condition {i + 1}: give the date and time.')
                continue
            conds.append({'type': 'date', 'at': d.isoformat()})
        elif ty == 'team':
            team = (form.get(f'team_{i}') or '').strip()
            if not team:
                problems.append(f'Condition {i + 1}: choose the team.')
                continue
            conds.append({'type': 'team', 'team': team[:60]})
    if problems or not conds:
        return _back(request, ' '.join(problems) or 'Add at least one condition.', 'error')
    r = db.scalar(select(ReleaseRule).where(ReleaseRule.course_id == cid(), ReleaseRule.item_kind == kind, ReleaseRule.item_id == oid))
    if r is None:
        r = ReleaseRule(course_id=cid(), item_kind=kind, item_id=oid, created_by=user.id, created_at=now())
        db.add(r)
    r.conditions, r.active = conds, True
    db.flush()
    audit(db, request, user, 'release_rule', f'release:{r.id}', item=f'{kind}:{oid}', conditions=conds)
    db.commit()
    return _back(request, f'"{release.title_of(db, kind, oid)}" now opens when: {release.describe(db, r)}.')


@router.post('/release/{rid}/remove')
def remove(rid: int, request: Request, user=Depends(require_staff), db: Session = Depends(get_db)):
    r = db.get(ReleaseRule, rid)
    if r is None or r.course_id != cid():
        raise HTTPException(404)
    audit(db, request, user, 'release_rule_remove', f'release:{r.id}', item=f'{r.item_kind}:{r.item_id}', conditions=r.conditions)
    db.delete(r)
    db.commit()
    return _back(request, 'Rule removed: the item is open as usual again.')


def _back(request, msg, kind='ok'):
    flash(request, msg, kind)
    return RedirectResponse('/teacher/release', status_code=303)
