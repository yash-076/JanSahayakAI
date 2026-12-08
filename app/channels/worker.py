"""PostgreSQL-backed worker: durable inbox, transactional intake and guarded outbox."""
import logging
import time
from threading import Event, Thread
import uuid

import httpx

from app.core.db import get_conn, audit
from app.core.errors import AIServiceUnavailable
from app.intake.tts import synthesize
from app.intake.masking import mask_pii
from app.channels.provider import send_whatsapp, readiness
from app.channels.service import advance, tr
from app.channels.store import save_state

log = logging.getLogger(__name__)


def _outbox(conn, conv, event_id, body):
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO channel_outbox(id, conversation_id, event_id, body)
            VALUES (%s, %s, %s, %s) ON CONFLICT(event_id) DO NOTHING""",
            (uuid.uuid4(), conv["id"], event_id, body[:1500]))


def _persist(conn, conv, event, state):
    state.pop("audio_id", None)
    audio = None
    if conv["channel"] == "voice":
        state["prompt"], _ = mask_pii(state.get("prompt", ""))
        try:
            audio = synthesize(state["prompt"], state.get("language", "hi"))
        except Exception:
            # A failed optional Sarvam prompt must not undo a registered complaint.
            audio = None
    if audio:
        state["audio_id"] = str(uuid.uuid4())
        state["audio_expires"] = int(time.time()) + 1800
    version = save_state(conn, conv, state)
    with conn.cursor() as cur:
        if audio:
            cur.execute("INSERT INTO channel_audio(id, conversation_id, version, audio) VALUES (%s, %s, %s, %s)", (state["audio_id"], conv["id"], version, audio))
        cur.execute("UPDATE channel_events SET status = 'processed', processed_at = now(), attempts = attempts + 1 WHERE id = %s", (event["id"],))
    if conv["channel"] == "whatsapp":
        _outbox(conn, conv, event["id"], state["prompt"])
    if not conv["state"].get("consented") and state.get("consented"):
        audit(conn, "citizen", "channel_consent", "channel_conversation", str(conv["id"]), {"channel": conv["channel"], "dialect": state.get("language")})
    audit(conn, "system", "channel_processed", "channel_conversation", str(conv["id"]),
          {"event_id": event["id"], "channel": conv["channel"], "stage": state.get("stage"), "public_id": state.get("public_id")})


def process_one() -> bool:
    """Hold only this conversation; intake, event completion and reply commit together."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""SELECT e.id, e.kind, e.turn, e.payload, e.attempts,
                   c.id AS conversation_id, c.channel, c.state, c.version
            FROM channel_events e JOIN channel_conversations c ON c.id = e.conversation_id
            WHERE e.status = 'queued' AND e.available_at <= now()
              AND NOT EXISTS (SELECT 1 FROM channel_events earlier WHERE earlier.conversation_id = e.conversation_id AND earlier.id < e.id AND earlier.status = 'queued')
            ORDER BY e.id LIMIT 1 FOR NO KEY UPDATE OF e, c SKIP LOCKED""")
        event = cur.fetchone()
        if not event:
            return False
        conv = {"id": event["conversation_id"], "channel": event["channel"], "state": event["state"], "version": event["version"]}
        if conv["channel"] == "voice" and (event["turn"] != conv["version"] or not conv["state"].get("consented")):
            cur.execute("UPDATE channel_events SET status = 'ignored', processed_at = now() WHERE id = %s", (event["id"],))
            return True
        try:
            with conn.transaction():  # Savepoint rolls back partial registration before retrying.
                state = advance(conn, conv["state"], conv["channel"], event["payload"], event["kind"])
                _persist(conn, conv, event, state)
        except Exception as exc:
            attempts = event["attempts"] + 1
            terminal = isinstance(exc, ValueError) or attempts >= 3
            # Never log the exception string: provider errors can contain authenticated URLs.
            log.warning("Channel event %s failed: %s", event["id"], type(exc).__name__)
            cur.execute("""UPDATE channel_events SET status = %s, attempts = %s, error_code = %s,
                available_at = now() + (%s * interval '1 second') WHERE id = %s""",
                ("failed" if terminal else "queued", attempts, type(exc).__name__, attempts * 10, event["id"]))
            if terminal:
                state = dict(conv["state"])
                state.pop("audio_id", None)
                state["prompt"] = tr(state, "We could not process that input. Your earlier draft is kept. Please repeat the input, send a shorter supported recording/photo, or type on WhatsApp. No new complaint was registered from the failed input.", "यह जानकारी संसाधित नहीं हो सकी। पुराना ड्राफ्ट सुरक्षित है। दोबारा जानकारी, छोटी समर्थित आवाज़/फोटो भेजें या WhatsApp पर लिखें। असफल जानकारी से नई शिकायत दर्ज नहीं हुई।")
                save_state(conn, conv, state)
                if conv["channel"] == "whatsapp":
                    _outbox(conn, conv, event["id"], state["prompt"])
                audit(conn, "system", "channel_processing_failed", "channel_conversation", str(conv["id"]), {"event_id": event["id"], "error_code": type(exc).__name__})
        return True


def deliver_one() -> bool:
    """Mark before the network call; ambiguous delivery is never automatically resent."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE channel_outbox SET status = 'unknown', error_code = 'worker_interrupted', updated_at = now() WHERE status = 'sending' AND updated_at < now() - interval '2 minutes'")
        cur.execute("""SELECT o.id, o.body, c.sender, c.peer,
                e.created_at < now() - interval '23 hours' AS expired
            FROM channel_outbox o JOIN channel_conversations c ON c.id = o.conversation_id
            JOIN channel_events e ON e.id = o.event_id
            WHERE o.status = 'pending'
              AND NOT EXISTS (SELECT 1 FROM channel_outbox earlier JOIN channel_events pe ON pe.id = earlier.event_id
                  WHERE earlier.conversation_id = o.conversation_id AND earlier.status IN ('pending', 'sending') AND pe.id < e.id)
            ORDER BY o.created_at, e.id LIMIT 1 FOR UPDATE OF o SKIP LOCKED""")
        item = cur.fetchone()
        if not item:
            return False
        if item["expired"]:
            cur.execute("UPDATE channel_outbox SET status = 'expired', error_code = 'reply_window_elapsed', updated_at = now() WHERE id = %s", (item["id"],))
            return True
        cur.execute("UPDATE channel_outbox SET status = 'sending', updated_at = now() WHERE id = %s", (item["id"],))
    status, error, sid = "sent", None, None
    try:
        sid = send_whatsapp(str(item["id"]), item["sender"], item["peer"], item["body"])
    except httpx.HTTPStatusError as exc:
        status = "failed" if 400 <= exc.response.status_code < 500 else "unknown"
        error = f"http_{exc.response.status_code}"
    except Exception as exc:
        status, error = "unknown", type(exc).__name__
    with get_conn() as conn, conn.cursor() as cur:
        # A signed delivery callback may have arrived first; preserve its newer status.
        cur.execute("""UPDATE channel_outbox SET status = %s, message_sid = COALESCE(message_sid, %s),
            error_code = %s, updated_at = now() WHERE id = %s AND status = 'sending'""", (status, sid, error, item["id"]))
    return True


def tick_health():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO channel_worker_health(name) VALUES ('twilio') ON CONFLICT(name) DO UPDATE SET last_seen_at = now()")
        cur.execute("DELETE FROM channel_audio WHERE expires_at < now()")


def run(stop: Event):
    while not stop.is_set():
        try:
            tick_health()
            processed = process_one()
            delivered = deliver_one()
            stop.wait(.2 if processed or delivered else 2)
        except Exception as exc:
            log.warning("Twilio worker unavailable: %s", type(exc).__name__)
            stop.wait(5)


def start_worker():
    config = readiness()
    if not (config["whatsapp_ready"] or config["voice_ready"]):
        return None
    stop = Event()
    thread = Thread(target=run, args=(stop,), name="twilio-intake", daemon=True)
    thread.start()
    return stop, thread


if __name__ == "__main__":
    handle = start_worker()
    if not handle:
        raise SystemExit("Configure and enable Twilio channels before starting the worker.")
    try:
        handle[1].join()
    except KeyboardInterrupt:
        handle[0].set()
