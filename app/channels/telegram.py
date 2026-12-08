"""Direct Telegram Bot API polling; no webhook, tunnel or messaging intermediary."""
import logging
import re
from threading import Event, Thread

import httpx

from app.core.config import settings
from app.core.db import get_conn
from app.channels.store import conversation, enqueue

log = logging.getLogger(__name__)


def ready():
    return bool(settings.telegram_enabled and re.fullmatch(r"[1-9]\d*:[A-Za-z0-9_-]{20,}", settings.telegram_bot_token))


def bot_id():
    return settings.telegram_bot_token.split(":", 1)[0]


def api(method, payload):
    if not ready():
        raise ValueError("Telegram is not configured")
    # Tokens are part of Telegram URLs. Do not log request URLs or exception text.
    response = httpx.post(f"https://api.telegram.org/bot{settings.telegram_bot_token}/{method}", json=payload, timeout=15)
    response.raise_for_status()
    data = response.json()
    if not data.get("ok"):
        raise ValueError("Telegram API rejected request")
    return data["result"]


def ignored_reason(update):
    """Diagnostic categories only: never log message text or account identifiers."""
    if not update.get("message"):
        return "non_message_update"
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    if chat.get("type") != "private":
        return "non_private_chat"
    if sender.get("is_bot"):
        return "bot_sender"
    if not isinstance(chat.get("id"), int) or isinstance(chat.get("id"), bool):
        return "invalid_chat_id"
    if chat.get("id") != sender.get("id"):
        return "sender_mismatch"
    return None


def normalize(update):
    """Retain only supported private-chat input; ignore edits, groups and bots."""
    if ignored_reason(update):
        return None
    message = update["message"]
    chat = message["chat"]
    text = str(message.get("text") or message.get("caption") or "")[:10000]
    commands = {"/start": "start", "/new": "new", "/cancel": "cancel", "/help": "help", "/english": "english", "/hindi": "hindi"}
    head = text.split(maxsplit=1)[0].split("@", 1)[0].lower() if text else ""
    payload = {"Body": commands.get(head, text)}
    location = message.get("location") or (message.get("venue") or {}).get("location")
    if location:
        payload.update(Latitude=location["latitude"], Longitude=location["longitude"], Label=(message.get("venue") or {}).get("title", "Citizen-shared issue location"))
    media = message.get("voice") or message.get("audio")
    if media:
        payload.update(NumMedia=1, MediaUrl0=media["file_id"], MediaContentType0=media.get("mime_type", "audio/ogg"))
    elif message.get("photo"):
        payload.update(NumMedia=1, MediaUrl0=message["photo"][-1]["file_id"], MediaContentType0="image/jpeg")
    elif not text and not location:
        payload["Unsupported"] = True
    return str(chat["id"]), payload


def receipt_metadata(update):
    """Describe a delivery before filtering, without its text or raw user IDs."""
    from app.access.tracking import account_marker
    message = update.get("message") or {}
    sender = message.get("from") or {}
    chat = message.get("chat") or {}
    kind = ",".join(key for key in update if key != "update_id" and re.fullmatch(r"[a-z_]+", key))[:80]
    marker = account_marker(bot_id(), str(sender["id"])) if isinstance(sender.get("id"), int) else "unavailable"
    return {"kind": kind, "account_check": marker, "private_chat": chat.get("type") == "private", "ignored_reason": ignored_reason(update)}


def poll_once():
    if not ready():
        return False
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO telegram_poll_offsets(bot_id) VALUES (%s) ON CONFLICT DO NOTHING", (bot_id(),))
        # Serialize pollers for the same bot, including across backend processes.
        cur.execute("SELECT next_update_id FROM telegram_poll_offsets WHERE bot_id = %s FOR UPDATE SKIP LOCKED", (bot_id(),))
        row = cur.fetchone()
        if row is None:
            return False
        offset = row["next_update_id"]
        # Receive all default update types so unsupported deliveries are visible
        # in diagnostics instead of being silently excluded at Telegram.
        updates = api("getUpdates", {"offset": offset, "limit": 100, "timeout": 0, "allowed_updates": []})
        for update in updates:
            update_id = update.get("update_id")
            if not isinstance(update_id, int) or update_id < offset:
                continue
            log.warning("Telegram delivery %s: %s", update_id, receipt_metadata(update))
            normalized = normalize(update)
            if normalized:
                peer, payload = normalized
                conv = conversation(conn, "telegram", f"{bot_id()}:{peer}", peer, bot_id())
                enqueue(conn, conv, f"telegram:{bot_id()}:{update_id}", "message", payload)
            else:
                log.warning("Telegram update %s ignored: %s", update_id, ignored_reason(update))
            offset = max(offset, update_id + 1)
        # Telegram acknowledges this batch only on the next request. Inbox and
        # cursor commit together; after a crash the unique event key deduplicates.
        cur.execute("UPDATE telegram_poll_offsets SET next_update_id = %s WHERE bot_id = %s", (offset, bot_id()))
        cur.execute("INSERT INTO channel_worker_health(name) VALUES ('telegram_poll') ON CONFLICT(name) DO UPDATE SET last_seen_at = now()")
    return bool(updates)


def send_message(sender, peer, body):
    if sender != bot_id() or not re.fullmatch(r"[1-9]\d*", peer):
        raise ValueError("Telegram participant mismatch")
    result = api("sendMessage", {"chat_id": int(peer), "text": body[:1500]})
    if not isinstance(result.get("message_id"), int):
        raise ValueError("Missing Telegram message identifier")
    return f"telegram:{sender}:{peer}:{result['message_id']}"


def download_media(file_id, maximum):
    result = api("getFile", {"file_id": file_id})
    path = result.get("file_path", "")
    if not re.fullmatch(r"[A-Za-z0-9_/.-]+", path) or any(part in {".", "..", ""} for part in path.split("/")):
        raise ValueError("Unsafe Telegram file path")
    if result.get("file_size", 0) > maximum:
        raise ValueError("Media exceeds upload limit")
    with httpx.stream("GET", f"https://api.telegram.org/file/bot{settings.telegram_bot_token}/{path}", timeout=20, follow_redirects=False) as response:
        response.raise_for_status()
        if response.status_code != 200 or int(response.headers.get("content-length", "0")) > maximum:
            raise ValueError("Invalid Telegram media response")
        content = bytearray()
        for chunk in response.iter_bytes(65536):
            content.extend(chunk)
            if len(content) > maximum:
                raise ValueError("Media exceeds upload limit")
        if not content:
            raise ValueError("Empty media")
        return bytes(content), response.headers.get("content-type", "").split(";")[0].lower()


def run(stop):
    while not stop.is_set():
        try:
            poll_once()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 409:
                log.error("Telegram polling conflict (HTTP 409): another receiver is polling this bot. Stop that receiver or rotate the token in BotFather and update backend .env.")
            elif exc.response.status_code == 401:
                log.error("Telegram token rejected (HTTP 401): update TELEGRAM_BOT_TOKEN in backend .env and restart.")
            else:
                log.warning("Telegram polling unavailable: HTTP %s", exc.response.status_code)
        except Exception as exc:
            log.warning("Telegram polling unavailable: %s", type(exc).__name__)
        stop.wait(2)


def start_poller():
    if not ready():
        return None
    stop = Event()
    thread = Thread(target=run, args=(stop,), name="telegram-poll", daemon=True)
    thread.start()
    return stop, thread
