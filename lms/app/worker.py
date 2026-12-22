"""The background worker: runs queued jobs one at a time (RQ on Redis), and once a minute checks
whether the daily digest is due (semester dates and send time are set on the Admin page)."""
import logging
import threading
import time

from redis import Redis
from rq import Queue, SimpleWorker

from . import config, digest, tasks
from .db import SessionLocal

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(name)s %(levelname)s %(message)s')
log = logging.getLogger('lms.worker')


def scheduler(q):
    last_clean = 0
    while True:
        try:
            db = SessionLocal()
            try:
                from . import ctx
                from .models import Course
                for course in db.query(Course).filter(Course.status == 'active'):
                    with ctx.using(course.id):
                        jid = f'daily-digest-{course.id}-' + time.strftime('%Y%m%d')
                        if digest.due(db) and not q.fetch_job(jid):
                            q.enqueue('app.tasks.send_digest', course_id=course.id, job_id=jid, job_timeout=config.AI_TIMEOUT + 120)
                            log.info('daily digest queued for course %s', course.code)
                        try:                     # 2.2 reminders (only courses that turned them on); idempotent per user
                            from . import automation
                            n = automation.run(db)
                            db.commit()
                            if n:
                                log.info('%s reminders for course %s', n, course.code)
                        except Exception:
                            db.rollback()
                            log.exception('reminders failed for course %s', course.code)
                try:                             # 2.11.4 (QW-4): the personal daily digest, once a day from 07:00 Asia/Dhaka
                    from datetime import datetime as _dt
                    from zoneinfo import ZoneInfo
                    local = _dt.now(ZoneInfo('Asia/Dhaka'))
                    if local.hour >= 7 and q.connection.set('lms:mydigest:' + local.strftime('%Y%m%d'), '1', nx=True, ex=2 * 86400):
                        from . import prefs
                        prefs.send_digests(db, log=log.info)
                except Exception:
                    db.rollback()
                    log.exception('personal digests failed')
                try:                             # 2.4 (LMS-019): timed attempts whose time ran out are submitted with the saved answers
                    from . import logic
                    n = logic.finalize_all_expired(db)
                    db.commit()
                    if n:
                        log.info('%s timed attempts auto-submitted', n)
                except Exception:
                    db.rollback()
                    log.exception('auto-submit sweep failed')
            finally:
                db.close()
            for qid in tasks.due_release_notices():
                jid = f'release-notice-{qid}'
                if not q.fetch_job(jid):
                    q.enqueue('app.tasks.notify_release', qid, job_id=jid)
            if time.time() - last_clean > 86400:
                tasks.clean_old_jobs()
                last_clean = time.time()
        except Exception:
            log.exception('scheduler tick failed')
        time.sleep(60)


def main():
    conn = Redis.from_url(config.REDIS_URL)
    q = Queue('lms', connection=conn)
    try:                                              # 2.6.4: jobs cut off by the last restart are closed, with "Run again"
        cut = tasks.mark_interrupted()
        if cut:
            log.warning('marked %d interrupted AI job(s): %s', len(cut), cut)
    except Exception:
        log.exception('could not check for interrupted jobs')
    threading.Thread(target=scheduler, args=(q,), daemon=True).start()
    # SimpleWorker runs each job in this process (no fork), so jobs never share database connections
    # with the scheduler thread; jobs still run strictly one at a time.
    SimpleWorker([q], connection=conn).work(with_scheduler=False)


if __name__ == '__main__':
    main()
