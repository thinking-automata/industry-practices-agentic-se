"""2.8: Admin › Notify (compose -> review with preview, test to myself, confirm with the count -> send through the worker),
and every user's email preferences (/account/email)."""
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config, jobs, mailer, notify as N
from ..db import get_db
from ..models import Course, CourseMember, Notice, NoticeRecipient, User
from ..security import audit, csrf_protect, flash, require_admin, require_user
from ..web import render

router = APIRouter(dependencies=[Depends(csrf_protect)])


def back(url, request, msg=None, kind='ok'):
    if msg:
        flash(request, msg, kind)
    return RedirectResponse(url, status_code=303)


def _courses(db):
    return list(db.scalars(select(Course).where(Course.demo_env_id.is_(None)).order_by(Course.code)))


def _teams(db):
    rows = db.execute(select(CourseMember.course_id, CourseMember.team).where(CourseMember.team.is_not(None), CourseMember.active.is_(True))
                      .distinct()).all()
    out = {}
    for cid, team in rows:
        out.setdefault(cid, []).append(team)
    return {k: sorted(v) for k, v in out.items()}


def _mine(db, nid, user):
    n = db.get(Notice, nid)
    if n is None:
        raise HTTPException(404)
    return n


@router.get('/admin/notify')
def compose(request: Request, edit: int = 0, user=Depends(require_admin), db: Session = Depends(get_db)):
    n = db.get(Notice, edit) if edit else None
    if n is not None and n.status != 'draft':
        n = None
    recent = list(db.scalars(select(Notice).where(Notice.status != 'draft').order_by(Notice.id.desc()).limit(20)))
    return render(request, 'admin/notify.html', user=user, n=n, a=(n.audience if n else {'mode': 'course'}), cats=N.CATEGORIES, roles=N.ROLES,
                  courses=_courses(db), teams=_teams(db), recent=recent, counts={x.id: N.counts(db, x.id) for x in recent},
                  email_ok=config.email_configured(), essential=N.ESSENTIAL)


@router.post('/admin/notify')
def review_create(request: Request, category: str = Form(...), title: str = Form(''), body: str = Form(''), link: str = Form(''),
                  link_label: str = Form(''), mode: str = Form(''), people: str = Form(''), role: str = Form(''), course_id: str = Form(''),
                  course_role: str = Form('all'), team: str = Form(''), draft_id: str = Form(''),
                  user=Depends(require_admin), db: Session = Depends(get_db)):
    title, body, link = title.strip()[:200], body.strip()[:10000], link.strip()[:500]
    if category not in N.LABEL or not title or not body:
        return back('/admin/notify', request, 'Choose a category and write a subject and a message.', 'error')
    if link and not link.startswith(('https://', '/')):
        return back('/admin/notify', request, 'A link must start with https:// or / (a page of this LMS).', 'error')
    if link.startswith('/'):
        link = config.SITE_URL + link
    audience = {'mode': mode, 'people': people[:5000], 'role': role, 'course_id': course_id, 'course_role': course_role, 'team': team}
    try:
        users, cid, desc = N.resolve(db, audience)
    except ValueError as e:
        return back('/admin/notify', request, f'Recipients: {e}.', 'error')
    audience['description'] = desc
    n = db.get(Notice, int(draft_id)) if draft_id.isdigit() else None
    if n is None or n.status != 'draft':
        n = Notice(created_by=user.id, status='draft')
        db.add(n)
    n.category, n.title, n.body, n.link, n.link_label = category, title, body, link or None, link_label.strip()[:80] or None
    n.audience, n.course_id, n.ai_draft = audience, cid, None
    db.flush()
    audit(db, request, user, 'notify_review', f'notice:{n.id}', category=category, audience=desc, recipients=len(users))
    db.commit()
    return RedirectResponse(f'/admin/notify/{n.id}', status_code=303)


@router.get('/admin/notify/{nid}')
def review(nid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    n = _mine(db, nid, user)
    if n.status == 'draft':
        users, _, _ = N.resolve(db, n.audience)
        will = sum(1 for u in users if u.email and not u.demo_env_id and N.wants(u, n.category))
        return render(request, 'admin/notify_review.html', user=user, n=n, users=users, will=will, label=N.LABEL.get(n.category),
                      essential=n.category in N.ESSENTIAL, max_recipients=N.MAX_RECIPIENTS,
                      text=mailer.preview_text('notice', **N.payload(n, users[0] if users else None, user.full_name)))
    rows = list(db.scalars(select(NoticeRecipient).where(NoticeRecipient.notice_id == n.id).order_by(NoticeRecipient.id)))
    names = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_([r.user_id for r in rows if r.user_id])))}
    return render(request, 'admin/notify_status.html', user=user, n=n, rows=rows, names=names, c=N.counts(db, n.id),
                  label=N.LABEL.get(n.category), refresh=n.status == 'sending')


@router.get('/admin/notify/{nid}/preview', response_class=HTMLResponse)
def preview(nid: int, user=Depends(require_admin), db: Session = Depends(get_db)):
    n = _mine(db, nid, user)
    users, _, _ = N.resolve(db, n.audience) if n.status == 'draft' else ([], None, '')
    html = mailer.preview_html(N.subject(n), 'notice', **N.payload(n, users[0] if users else None, user.full_name))
    return HTMLResponse(html, headers={'Content-Security-Policy': mailer.PREVIEW_CSP, 'X-Frame-Options': 'SAMEORIGIN'})


@router.post('/admin/notify/{nid}/test')
def send_test(nid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    n = _mine(db, nid, user)
    if not config.email_configured() or not user.email:
        return back(f'/admin/notify/{nid}', request, 'Email is not configured, or your account has no email.', 'error')
    jobs.enqueue('app.tasks.send_email', user.email, '[Test] ' + N.subject(n), 'notice', N.payload(n, user, user.full_name))
    audit(db, request, user, 'notify_test', f'notice:{n.id}', to=user.email)
    db.commit()
    return back(f'/admin/notify/{nid}', request, f'Test queued to {user.email} only.')


@router.post('/admin/notify/{nid}/send')
def send(nid: int, request: Request, confirm: str = Form(''), user=Depends(require_admin), db: Session = Depends(get_db)):
    n = _mine(db, nid, user)
    if n.status != 'draft':
        return back(f'/admin/notify/{nid}', request, 'This notice was already sent.', 'error')
    users, _, _ = N.resolve(db, n.audience)
    if not users:
        return back(f'/admin/notify/{nid}', request, 'No one would receive it.', 'error')
    if confirm.strip() != str(len(users)):
        return back(f'/admin/notify/{nid}', request, f'Type {len(users)} to confirm the number of recipients.', 'error')
    if len(users) > N.MAX_RECIPIENTS:
        return back(f'/admin/notify/{nid}', request, f'At most {N.MAX_RECIPIENTS} recipients at once.', 'error')
    if N.sends_last_hour(db, user) >= N.MAX_SENDS_PER_HOUR:
        return back(f'/admin/notify/{nid}', request, f'At most {N.MAX_SENDS_PER_HOUR} notices an hour. Try again later.', 'error')
    if not config.email_configured():
        return back(f'/admin/notify/{nid}', request, 'Email is not configured on this server.', 'error')
    rows = N.queue(db, n, users)
    audit(db, request, user, 'notify_send', f'notice:{n.id}', category=n.category, audience=n.audience.get('description'),
          recipients=len(rows), queued=sum(r.status == 'queued' for r in rows))
    db.commit()
    jobs.enqueue('app.notify.run', n.id, timeout=max(600, 5 * len(rows)))
    return back(f'/admin/notify/{nid}', request, f'Queued for {sum(r.status == "queued" for r in rows)} recipient(s).')


@router.post('/admin/notify/{nid}/bangla')
def bangla_draft(nid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    """Optional: a Bangla draft through the administrator's own free AI (orchestrator, $0). A draft only; the message is unchanged."""
    from ..assist import gateway as G
    n = _mine(db, nid, user)
    if not G.ready(db, user, 'notice_bn')[0]:
        return back(f'/admin/notify/{nid}', request, 'Connect your own AI (My AI assistant) to get a Bangla draft.', 'error')
    r = G.run(db, user, 'notice_bn', n.course_id, 'ADMINISTRATOR', {'title': n.title, 'body': n.body}, use_cache=False)
    if not r.get('ok'):
        return back(f'/admin/notify/{nid}', request, r.get('message') or 'The AI could not make a draft now.', 'error')
    n.ai_draft = {'title': r['data']['title'], 'body': r['data']['body'], 'model': r.get('model')}
    audit(db, request, user, 'notify_bangla_draft', f'notice:{n.id}', model=r.get('model'))
    db.commit()
    return back(f'/admin/notify/{nid}', request, 'Bangla draft ready below. Nothing changes until you choose to use it.')


@router.post('/admin/notify/{nid}/use-draft')
def use_draft(nid: int, request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    n = _mine(db, nid, user)
    if n.status != 'draft' or not n.ai_draft:
        raise HTTPException(404)
    n.title, n.body, n.ai_draft = n.ai_draft['title'][:200], n.ai_draft['body'][:10000], None
    audit(db, request, user, 'notify_use_draft', f'notice:{n.id}')
    db.commit()
    return back(f'/admin/notify/{nid}', request, 'The Bangla draft is now the message. Check it before sending.')


# ---------------- every user's email preferences ----------------
@router.get('/account/email')
def prefs(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    from .. import prefs as P                                   # 2.11.4 (QW-4): instant / daily digest / off per category
    return render(request, 'account_email.html', user=user, cats=P.CATS, modes=P.MODES, current={k: P.mode(user, k) for k, _, _ in P.CATS})


@router.post('/account/email')
async def prefs_save(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    form = await request.form()
    from .. import prefs as P
    u = db.get(User, user.id)
    modes = P.save(u, lambda k: form.get(k))
    audit(db, request, user, 'email_prefs', f'user:{u.id}', **modes)
    db.commit()
    return back('/account/email', request, 'Email preferences saved.')
