"""2.12.16: the weekly dependency check. The host runs pip-audit against the image's requirements.lock (deploy/depcheck.sh,
weekly cron) and writes the result to status/depcheck.json; this module reads it for Admin › System and emails the owner
admin only when something changed: a vulnerability that was not there before, or a fixed release for one that was open.
No change: no email. The first result only sets the baseline (what is open at install time is already known).

2.12.17 (re-audit L-5, I-1): two failed checks in a row are emailed once; the new state is saved only together with the
queued email (if queueing fails, nothing is saved and the next run tries again); packages pip-audit skipped are listed,
never counted as clean; the "not reachable" note is shown only for the advisory it was written for."""
import json
import os

from . import config

SETTING = 'depcheck_notified'
ERRORS_BEFORE_MAIL = 2
# notes on open findings that were checked by hand (security-audit-2026-12-24.md, S9), keyed by package and advisory id/alias
NOTES = {('pillow', 'CVE-2026-137940'): 'Not reachable from the LMS: Pillow is there only for fpdf2, no LMS code uses ImageMath, '
                                         'and uploads take no TIFF (audit S9). Upgrade as soon as a fixed release appears.'}


def path():
    return os.environ.get('DEPCHECK_FILE') or os.path.join(os.path.dirname(config.HOST_STATUS_FILE), 'depcheck.json')


def load():
    try:
        with open(path()) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _note(name, ids):
    for i in ids:
        if (name.lower(), i) in NOTES:
            return NOTES[(name.lower(), i)]
    return None


def findings(data):
    """[{name, version, id, aliases, fix_versions, note}] from pip-audit's JSON (inside the host's wrapper)."""
    out = []
    audit = (data or {}).get('result') or {}
    for dep in audit.get('dependencies') or []:
        for v in dep.get('vulns') or []:
            f = {'name': dep.get('name', ''), 'version': dep.get('version', ''), 'id': v.get('id', ''),
                 'aliases': list(v.get('aliases') or []), 'fix_versions': list(v.get('fix_versions') or [])}
            f['note'] = None if f['fix_versions'] else _note(f['name'], [f['id']] + f['aliases'])
            out.append(f)
    return sorted(out, key=lambda f: (f['name'].lower(), f['id']))


def skipped(data):
    """Packages pip-audit could not check (skip_reason): shown, never counted as clean."""
    audit = (data or {}).get('result') or {}
    return sorted(({'name': d.get('name', ''), 'reason': d.get('skip_reason', '')} for d in audit.get('dependencies') or [] if d.get('skip_reason')),
                  key=lambda d: d['name'].lower())


def summary(data):
    """For the admin page: when, which version, ok, the open findings and whether a fix exists for each."""
    if not data:
        return None
    fs = findings(data)
    deps = ((data.get('result') or {}).get('dependencies')) or []
    return {'checked_at': data.get('checked_at'), 'version': data.get('version'), 'image': data.get('image'), 'error': data.get('error'),
            'findings': fs, 'fixable': [f for f in fs if f['fix_versions']], 'skipped': skipped(data), 'checked': len(deps)}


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
    """Compare the latest result with the last notified state; email the owner admin on a change, or after
    ERRORS_BEFORE_MAIL failed checks in a row. Returns what happened."""
    from . import settings
    from .models import Setting
    data = data if data is not None else load()
    row = db.get(Setting, SETTING)
    saved = dict(row.value or {}) if row else {}
    to = config.OWNER_ADMIN_EMAIL
    from .jobs import enqueue
    send = send or enqueue

    def save_and_send(value, mail=None):
        """L-5: the state and the queued email go together: if queueing fails, nothing is saved (the next run tries again)."""
        settings.put(db, SETTING, value)
        db.flush()
        if mail:
            try:
                send('app.tasks.send_email', to, *mail)
            except Exception:
                db.rollback()
                raise
        db.commit()

    if not data or data.get('error'):
        errors = int(saved.get('errors') or 0) + 1
        mail = None
        if errors == ERRORS_BEFORE_MAIL:
            err = (data or {}).get('error') or 'no result file'
            mail = (f'Dependency check failed {errors} times in a row ({(data or {}).get("version") or "LMS"})', 'depcheck',
                    {'lines': [f'The check could not run: {err}'], 'failed': True, 'version': (data or {}).get('version'),
                     'checked_at': (data or {}).get('checked_at'), 'path': '/admin/system#deps'})
        save_and_send({**saved, 'errors': errors}, mail)
        return 'error notified' if mail else 'no result'
    fs = findings(data)
    old = saved.get('state')
    state = {'state': _state(fs), 'checked_at': data.get('checked_at'), 'errors': 0}
    if old is None:                                       # the first run: baseline only
        save_and_send(state)
        return 'baseline'
    new, fixed = changes(old, fs)
    if not new and not fixed:
        save_and_send(state)
        return 'no change'
    lines = [f'New: {f["name"]} {f["version"]} {f["id"]}' + (f' (fixed in {", ".join(f["fix_versions"])})' if f['fix_versions'] else ' (no fix yet)')
             for f in new]
    lines += [f'Fix released: {f["name"]} {f["version"]} {f["id"]}: upgrade to {", ".join(f["fix_versions"])}' for f in fixed]
    subject = ('Dependency check: ' + ('a fix is available' if fixed and not new else f'{len(new)} new vulnerabilit' + ('y' if len(new) == 1 else 'ies'))
               + f' ({data.get("version") or "LMS"})')
    save_and_send(state, (subject, 'depcheck', {'lines': lines, 'version': data.get('version'), 'checked_at': data.get('checked_at'),
                                                'path': '/admin/system#deps'}))
    return 'notified'
