"""Run automatic closure independently of whether Twilio is enabled."""
import logging
from threading import Event, Thread
from app.core.db import get_conn
from app.core.config import settings
from app.resolution.service import close_due

log=logging.getLogger(__name__)
def run(stop):
    while not stop.is_set():
        try:
            with get_conn() as conn:
                close_due(conn)
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO resolution_worker_health(name) VALUES ('resolution') ON CONFLICT(name) DO UPDATE SET last_seen_at=now()")
        except Exception as exc:
            log.warning('Resolution worker unavailable: %s',type(exc).__name__)
        stop.wait(60)

def start_worker():
    if not settings.database_url:return None
    stop=Event()
    thread=Thread(target=run,args=(stop,),name='resolution-deadlines',daemon=True)
    thread.start()
    return stop,thread
