"""Recoverable, single-job RCA runner with a durable 45-day cadence."""
import logging
from threading import Event, Thread
from app.core.config import settings
from app.core.db import get_conn
from app.oversight.service import claim, execute_run, fail_run

log=logging.getLogger(__name__)


def run(stop):
    while not stop.is_set():
        job=None
        try:
            with get_conn() as conn:job=claim(conn)
            if job:execute_run(job)
        except Exception as exc:
            log.warning('Periodic RCA unavailable: %s',type(exc).__name__)
            if job:
                try:
                    with get_conn() as conn:fail_run(conn,job['id'],type(exc).__name__)
                except Exception:log.warning('Could not record RCA worker failure')
        stop.wait(10)


def start_worker():
    if not settings.database_url:return None
    stop=Event()
    thread=Thread(target=run,args=(stop,),name='periodic-rca',daemon=True)
    thread.start()
    return stop,thread
