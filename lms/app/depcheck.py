"""2.12.16: the weekly dependency check. The host runs pip-audit against the image's requirements.lock (deploy/depcheck.sh,
weekly cron) and writes the result to status/depcheck.json; this module reads it for Admin › System and emails the owner
admin only when something changed: a vulnerability that was not there before, or a fixed release for one that was open.
No change: no email. The first result only sets the baseline (what is open at install time is already known)."""
import json
import os

from . import config

SETTING = 'depcheck_notified'


def path():
    return os.environ.get('DEPCHECK_FILE') or os.path.join(os.path.dirname(config.HOST_STATUS_FILE), 'depcheck.json')


def load():
    try:
        with open(path()) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def findings(data):
    """[{name, version, id, aliases, fix_versions}] from pip-audit's JSON (inside the host's wrapper)."""
    out = []
    audit = (data or {}).get('result') or {}
    for dep in audit.get('dependencies') or []:
        for v in dep.get('vulns') or []:
            out.append({'name': dep.get('name', ''), 'version': dep.get('version', ''), 'id': v.get('id', ''),
                        'aliases': list(v.get('aliases') or []), 'fix_versions': list(v.get('fix_versions') or [])})
    return sorted(out, key=lambda f: (f['name'].lower(), f['id']))


def summary(data):
    """For the admin page: when, which version, ok, the open findings and whether a fix exists for each."""
    if not data:
        return None
    fs = findings(data)
    return {'checked_at': data.get('checked_at'), 'version': data.get('version'), 'error': data.get('error'),
            'findings': fs, 'fixable': [f for f in fs if f['fix_versions']]}


def _state(fs):
    return {f'{f["name"].lower()}|{f["id"]}': sorted(f['fix_versions']) for f in fs}


def changes(old, fs):
    """(new findings, findings whose fix appeared since the last notice)."""
    new, fixed = [], []
    for f in fs:
        k = f'{f["name"].lower()}|{f["id"]}'
        if k not in old:
            new.append(f)
        elif f['fix_versions'] and not old[k]:
            fixed.append(f)
    return new, fixed


def notify(db, data=None, send=None):
    """Compare the latest result with the last notified state; email the owner admin on a change. Returns what happened."""
    from . import settings
    from .models import Setting
    data = data if data is not None else load()
    if not data or data.get('error'):
        return 'no result'
    fs = findings(data)
    row = db.get(Setting, SETTING)
    old = (row.value or {}).get('state') if row else None
    state = _state(fs)
    if old is None:                                       # the first run: baseline only
        settings.put(db, SETTING, {'state': state, 'checked_at': data.get('checked_at')})
        db.commit()
        return 'baseline'
    new, fixed = changes(old, fs)
    settings.put(db, SETTING, {'state': state, 'checked_at': data.get('checked_at')})
    db.commit()
    if not new and not fixed:
        return 'no change'
    to = config.OWNER_ADMIN_EMAIL
    lines = [f'New: {f["name"]} {f["version"]} {f["id"]}' + (f' (fixed in {", ".join(f["fix_versions"])})' if f['fix_versions'] else ' (no fix yet)')
             for f in new]
    lines += [f'Fix released: {f["name"]} {f["version"]} {f["id"]}: upgrade to {", ".join(f["fix_versions"])}' for f in fixed]
    subject = ('Dependency check: ' + ('a fix is available' if fixed and not new else f'{len(new)} new vulnerabilit' + ('y' if len(new) == 1 else 'ies'))
               + f' ({data.get("version") or "LMS"})')
    from .jobs import enqueue
    (send or enqueue)('app.tasks.send_email', to, subject, 'depcheck',
                      {'lines': lines, 'version': data.get('version'), 'checked_at': data.get('checked_at'), 'path': '/admin/system#deps'})
    return 'notified'
