"""2.6: Admin > Architecture (HLD and LLDs, from the code and deployment) and Admin > Live system grid. Admins only."""
import os

import markdown
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from .. import telemetry
from ..db import get_db
from ..security import require_admin
from ..web import render

router = APIRouter()
ARCH_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'architecture')
NODE_IDS = ('nginx', 'app', 'worker', 'db', 'redis', 'llm', 'embed', 'mail', 'ai', 'backup', 'host')


def _sections():
    out = []
    for f in sorted(os.listdir(ARCH_DIR)):
        if f.endswith('.md'):
            md = open(os.path.join(ARCH_DIR, f), encoding='utf-8').read()
            title = next((line[2:].strip() for line in md.splitlines() if line.startswith('# ')), f)
            body = '\n'.join(line for line in md.splitlines() if not line.startswith('# '))
            out.append({'id': f[:-3], 'title': title, 'html': __import__('app.callouts', fromlist=['transform']).transform(markdown.markdown(body, extensions=['tables', 'fenced_code'])),
                        'diagrams': _diagrams(f[:-3])})
    return out


def _diagrams(section_id):
    """2.6.3: the low-level design drawn (components, main flow, tables), from app/architecture/specs.py and the models."""
    from ..architecture import diagrams
    from ..models import Base
    return diagrams.render(section_id, Base.metadata)


def _facts(db):
    """Facts read from the running code and database, so the page cannot drift from the system."""
    from sqlalchemy import text
    from .. import __version__
    from ..main import all_routes
    from ..models import Base
    tables = sorted((t.name, len(t.columns)) for t in Base.metadata.sorted_tables)
    routes = {}
    for r in all_routes():
        mod = getattr(getattr(r, 'endpoint', None), '__module__', '') or ''
        if mod.startswith('app.routes.'):
            routes[mod.split('.')[-1]] = routes.get(mod.split('.')[-1], 0) + 1
    try:
        head = db.scalar(text('select version_num from alembic_version'))
    except Exception:
        head = None
    return {'version': __version__, 'migration': head, 'tables': tables, 'routes': sorted(routes.items())}


@router.get('/admin/architecture')
def architecture(request: Request, s: str = '', view: str = 'all', user=Depends(require_admin), db: Session = Depends(get_db)):
    """2.6.3: one subsystem at a time, chosen in a drop-down (s = section id, or 'facts'); view = all / component / sequence / data / notes."""
    sections = _sections()
    ids = [x['id'] for x in sections] + ['facts']
    s = s if s in ids else ids[0]
    view = view if view in VIEWS else 'all'
    current = next((x for x in sections if x['id'] == s), None)
    return render(request, 'admin/architecture.html', user=user, sections=sections, current=current, sel=s, view=view,
                  views=VIEWS, facts=_facts(db))


VIEWS = {'all': 'All diagrams and notes', 'component': 'Component diagram', 'sequence': 'Sequence diagram',
         'data': 'Data diagram', 'notes': 'Notes only'}


@router.get('/admin/system/grid')
def grid(request: Request, user=Depends(require_admin), db: Session = Depends(get_db)):
    return render(request, 'admin/grid.html', user=user, snap=telemetry.snapshot(db))


@router.get('/admin/system/grid.json')
def grid_json(user=Depends(require_admin), db: Session = Depends(get_db)):
    return JSONResponse(telemetry.snapshot(db), headers={'Cache-Control': 'no-store'})


@router.get('/admin/system/grid/{nid}.json')
def grid_events(nid: str, user=Depends(require_admin), db: Session = Depends(get_db)):
    if nid not in NODE_IDS:
        raise HTTPException(404)
    return JSONResponse({'node': nid, 'events': telemetry.events(db, nid)}, headers={'Cache-Control': 'no-store'})
