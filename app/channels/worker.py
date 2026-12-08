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
from app.channels import telegram
from app.access.service import identity
from app.access.tracking import bot_command

log = logging.getLogger(__name__)


def active_channels():
    config = readiness()
    return (["whatsapp"] if config["whatsapp_ready"] else []) + (["voice"] if config["voice_ready"] else []) + (["telegram"] if telegram.ready() else [])


def _outbox(conn, conv, event_id, body):
    with conn.cursor() as cur:
        cur.execute("""INSERT INTO channel_outbox(id, conversation_id, event_id, body, status)
            VALUES (%s, %s, %s, %s, %s) ON CONFLICT(event_id) DO NOTHING""",
            (uuid.uuid4(), conv["id"], event_id, body[:1500], "telegram_pending" if conv["channel"] == "telegram" else "pending"))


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
    if conv["channel"] in {"whatsapp", "telegram"}:
        _outbox(conn, conv, event["id"], state["prompt"])
    if not conv["state"].get("consented") and state.get("consented"):
        audit(conn, "citizen", "channel_consent", "channel_conversation", str(conv["id"]), {"channel": conv["channel"], "dialect": state.get("language")})
    audit(conn, "system", "channel_processed", "channel_conversation", str(conv["id"]),
          {"event_id": event["id"], "channel": conv["channel"], "stage": state.get("stage"), "public_id": state.get("public_id")})


def process_one() -> bool:
    """Hold only this conversation; intake, event completion and reply commit together."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""SELECT e.id, e.kind, e.turn, e.payload, e.attempts,
                   c.id AS conversation_id, c.channel, c.state, c.version, c.sender, c.peer
            FROM channel_events e JOIN channel_conversations c ON c.id = e.conversation_id
            WHERE ((c.channel = 'telegram' AND e.status = 'telegram_queued') OR (c.channel <> 'telegram' AND e.status = 'queued')) AND e.available_at <= now()
              AND c.channel = ANY(%s) AND (c.channel <> 'telegram' OR c.sender = %s)
              AND NOT EXISTS (SELECT 1 FROM channel_events earlier WHERE earlier.conversation_id = e.conversation_id AND earlier.id < e.id AND earlier.status IN ('queued', 'telegram_queued'))
            ORDER BY e.id LIMIT 1 FOR NO KEY UPDATE OF e, c SKIP LOCKED""", (active_channels(), telegram.bot_id()))
        event = cur.fetchone()
        if not event:
            return False
        conv = {"id": event["conversation_id"], "channel": event["channel"], "state": event["state"], "version": event["version"], "sender": event["sender"], "peer": event["peer"]}
        if conv["channel"] == "voice" and (event["turn"] != conv["version"] or not conv["state"].get("consented")):
            cur.execute("UPDATE channel_events SET status = 'ignored', processed_at = now() WHERE id = %s", (event["id"],))
            return True
        try:
            with conn.transaction():  # Savepoint rolls back partial registration before retrying.
                actor = {"role":"citizen", "bot_id":conv["sender"], "peer":conv["peer"]} if conv["channel"] == "telegram" else None
                token = identity.set(actor)
                try:
                    state = bot_command(conn, conv, event["payload"]) if actor else None
                    if state is None:
                        state = advance(conn, conv["state"], conv["channel"], event["payload"], event["kind"])
                finally:
                    identity.reset(token)
                _persist(conn, conv, event, state)
        except Exception as exc:
            attempts = event["attempts"] + 1
            terminal = isinstance(exc, ValueError) or attempts >= 3
            # Never log the exception string: provider errors can contain authenticated URLs.
            log.warning("Channel event %s failed: %s", event["id"], type(exc).__name__)
            cur.execute("""UPDATE channel_events SET status = %s, attempts = %s, error_code = %s,
                available_at = now() + (%s * interval '1 second') WHERE id = %s""",
                ("failed" if terminal else ("telegram_queued" if conv["channel"] == "telegram" else "queued"), attempts, type(exc).__name__, attempts * 10, event["id"]))
            if terminal:
                state = dict(conv["state"])
                state.pop("audio_id", None)
                state["prompt"] = tr(state, "We could not process that input. Your earlier draft is kept. Please repeat the input, send a shorter supported recording/photo, or type on WhatsApp. No new complaint was registered from the failed input.", "यह जानकारी संसाधित नहीं हो सकी। पुराना ड्राफ्ट सुरक्षित है। दोबारा जानकारी, छोटी समर्थित आवाज़/फोटो भेजें या WhatsApp पर लिखें। असफल जानकारी से नई शिकायत दर्ज नहीं हुई।")
                if conv["channel"] == "telegram":
                    state["prompt"] = state["prompt"].replace("WhatsApp", "Telegram")
                save_state(conn, conv, state)
                if conv["channel"] in {"whatsapp", "telegram"}:
                    _outbox(conn, conv, event["id"], state["prompt"])
                audit(conn, "system", "channel_processing_failed", "channel_conversation", str(conv["id"]), {"event_id": event["id"], "error_code": type(exc).__name__})
        return True


def deliver_one() -> bool:
    """Mark before the network call; ambiguous delivery is never automatically resent."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("UPDATE channel_outbox SET status = 'unknown', error_code = 'worker_interrupted', updated_at = now() WHERE status = 'sending' AND updated_at < now() - interval '2 minutes'")
        cur.execute("""SELECT o.id, o.body, c.sender, c.peer, c.channel,
                e.created_at < now() - interval '23 hours' AS expired
            FROM channel_outbox o JOIN channel_conversations c ON c.id = o.conversation_id
            JOIN channel_events e ON e.id = o.event_id
            WHERE ((c.channel = 'telegram' AND o.status = 'telegram_pending') OR (c.channel <> 'telegram' AND o.status = 'pending'))
              AND c.channel = ANY(%s) AND (c.channel <> 'telegram' OR c.sender = %s)
              AND NOT EXISTS (SELECT 1 FROM channel_outbox earlier JOIN channel_events pe ON pe.id = earlier.event_id
                  WHERE earlier.conversation_id = o.conversation_id AND earlier.status IN ('pending', 'telegram_pending', 'sending') AND pe.id < e.id)
            ORDER BY o.created_at, e.id LIMIT 1 FOR UPDATE OF o SKIP LOCKED""", (active_channels(), telegram.bot_id()))
        item = cur.fetchone()
        if not item:
            return False
        if item["expired"] and item.get("channel") != "telegram":
            cur.execute("UPDATE channel_outbox SET status = 'expired', error_code = 'reply_window_elapsed', updated_at = now() WHERE id = %s", (item["id"],))
            return True
        cur.execute("UPDATE channel_outbox SET status = 'sending', updated_at = now() WHERE id = %s", (item["id"],))
    status, error, sid = "sent", None, None
    try:
        if item.get("channel") == "telegram":
            sid = telegram.send_message(item["sender"], item["peer"], item["body"])
        else:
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
        cur.execute("INSERT INTO channel_worker_health(name) VALUES ('intake') ON CONFLICT(name) DO UPDATE SET last_seen_at = now()")
        cur.execute("DELETE FROM channel_audio WHERE expires_at < now()")


def run(stop: Event):
    while not stop.is_set():
        try:
            tick_health()
            processed = process_one()
            delivered = deliver_one()
            stop.wait(.2 if processed or delivered else 2)
        except Exception as exc:
            log.warning("Channel worker unavailable: %s", type(exc).__name__)
            stop.wait(5)


def start_worker():
    config = readiness()
    if not (config["whatsapp_ready"] or config["voice_ready"] or telegram.ready()):
        return None
    stop = Event()
    thread = Thread(target=run, args=(stop,), name="channel-intake", daemon=True)
    thread.start()
    return stop, thread


if __name__ == "__main__":
    handle = start_worker()
    if not handle:
        raise SystemExit("Configure and enable an intake channel before starting the worker.")
    try:
        handle[1].join()
    except KeyboardInterrupt:
        handle[0].set()
