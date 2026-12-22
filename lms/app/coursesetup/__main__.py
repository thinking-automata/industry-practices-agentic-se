"""python -m app.coursesetup COURSE_ID [--apply]   (without --apply: a dry run that changes nothing)"""
import sys

from ..db import SessionLocal
from ..security import audit
from . import apply


def main(argv):
    if not argv or not argv[0].isdigit():
        print(__doc__)
        return 2
    cid, real = int(argv[0]), '--apply' in argv
    db = SessionLocal()
    try:
        done = apply(db, cid, log=lambda m: print(('' if real else '[dry run] ') + m))
        if real:
            from .. import ctx
            with ctx.using(cid):
                audit(db, None, None, 'course_setup', f'course:{cid}', items=len(done))
            db.commit()
            print(f'applied: {len(done)} item(s)')
        else:
            db.rollback()
            print(f'dry run: {len(done)} item(s) would be added; nothing changed')
        return 0
    finally:
        db.close()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
