"""Authenticated Twilio entry points; no AI or media downloads on webhook threads."""
import hmac
import re
import time
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import Response

from app.core.config import settings
from app.core.db import get_conn, audit
from app.channels.provider import readiness, signature, SID, NUMBER, audio_token
from app.channels.store import conversation, enqueue, save_state
from app.channels.service import issue_prompt
from app.channels.voice import consent_twiml, render_voice, waiting_twiml

router = APIRouter()


def twiml(content='<Response/>'):
    return Response(content, media_type="application/xml", headers={"Cache-Control": "no-store"})


async def authenticated_form(request: Request):
    config = readiness()
    if not config["enabled"] or not config["credentials_configured"] or not config["public_url_configured"]:
        raise HTTPException(503, "Twilio channels need backend configuration.")
    raw_path = request.scope.get("raw_path", request.url.path.encode()).decode("ascii")
    query = request.scope.get("query_string", b"").decode("ascii")
    url = settings.twilio_public_base_url + raw_path + ("?" + query if query else "")
    if request.method == "GET":
        if len(query) > 32768:
            raise HTTPException(413, "Webhook exceeds size limit")
        form = request.query_params
        # Twilio signs GET query parameters as part of the exact URL, not again
        # as POST form fields. Preserve the original encoding and ordering.
        signature_fields = {}
    else:
        content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/x-www-form-urlencoded":
            raise HTTPException(415, "Twilio form webhook required; configure HTTP POST with form-encoded parameters, or HTTP GET for the initial voice URL.")
        body = await request.body()
        if len(body) > 32768:
            raise HTTPException(413, "Webhook exceeds size limit")
        form = await request.form()
        signature_fields = form
    received = request.headers.get("x-twilio-signature", "")
    if not received or not received.isascii() or len(received) > 128 or not hmac.compare_digest(received, signature(url, signature_fields)) or form.get("AccountSid") != settings.twilio_account_sid:
        raise HTTPException(403, "Invalid Twilio signature or account")
    if request.url.path.startswith("/webhooks/twilio/voice"):
        validate_participants(form, "voice")
    return form


FormData = Annotated[object, Depends(authenticated_form)]


def validate_participants(form, channel):
    config = readiness()
    sender, recipient = str(form.get("From", "")), str(form.get("To", ""))
    if channel == "whatsapp":
        if not config["whatsapp_ready"] or recipient != settings.twilio_whatsapp_from or not sender.startswith("whatsapp:") or not NUMBER.fullmatch(sender[9:]):
            raise HTTPException(403, "Unconfigured WhatsApp sender or participant")
    else:
        if not config["voice_ready"] or not NUMBER.fullmatch(sender) or not NUMBER.fullmatch(recipient):
            raise HTTPException(403, "Unconfigured phone number or unavailable caller identity")
        direction = str(form.get("Direction", ""))
        # Recording callbacks may omit Direction. Infer it only when exactly
        # one participant is our configured Twilio number.
        if not direction:
            direction = "inbound" if recipient == settings.twilio_phone_number else "outbound-api"
        if direction == "inbound" and recipient == settings.twilio_phone_number and sender != recipient:
            return sender, recipient
        if direction in {"outbound-api", "outbound-dial"} and sender == settings.twilio_phone_number and sender != recipient:
            # Persist the external participant as peer for either direction.
            return recipient, sender
        raise HTTPException(403, "Call direction does not match the configured Twilio number")
    return sender, recipient


def call_conversation(conn, form):
    peer, sender = validate_participants(form, "voice")
    call_sid = str(form.get("CallSid", ""))
    if not re.fullmatch(r"CA[0-9a-fA-F]{32}", call_sid):
        raise HTTPException(400, "Invalid call identifier")
    return conversation(conn, "voice", call_sid, peer, sender)


@router.post("/webhooks/twilio/whatsapp")
def whatsapp_webhook(form: FormData):
    peer, sender = validate_participants(form, "whatsapp")
    message_sid = str(form.get("MessageSid", ""))
    if not re.fullmatch(r"(?:SM|MM)[0-9a-fA-F]{32}", message_sid):
        raise HTTPException(400, "Invalid message identifier")
    try:
        num_media = int(form.get("NumMedia", "0"))
    except ValueError as exc:
        raise HTTPException(400, "Invalid media count") from exc
    if not 0 <= num_media <= 10 or len(str(form.get("Body", ""))) > 10000:
        raise HTTPException(400, "Message exceeds intake limits")
    payload = {key: str(form[key]) for key in ("Body", "NumMedia", "MediaUrl0", "MediaContentType0", "Latitude", "Longitude", "Label", "Address") if key in form}
    with get_conn() as conn:
        conv = conversation(conn, "whatsapp", peer, peer, sender)
        enqueue(conn, conv, "whatsapp:" + message_sid, "message", payload)
    return twiml()


@router.api_route("/webhooks/twilio/voice", methods=["GET", "POST"])
def voice_start(form: FormData):
    with get_conn() as conn:
        conv = call_conversation(conn, form)
    return twiml(render_voice(conv))


@router.post("/webhooks/twilio/voice/consent")
def voice_consent(form: FormData, attempt: int = Query(0, ge=0, le=10)):
    dialect = {"1": "hi", "2": "en", "3": "bhojpuri", "4": "awadhi"}.get(str(form.get("Digits", "")))
    with get_conn() as conn:
        conv = call_conversation(conn, form)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM channel_conversations WHERE id = %s FOR NO KEY UPDATE", (conv["id"],))
            conv = cur.fetchone()
        if conv["state"].get("consented"):
            return twiml(render_voice(conv))
        if not dialect:
            return twiml(consent_twiml(attempt))
        state = {**conv["state"], "language": dialect, "consented": True, "stage": "collect"}
        state["prompt"] = issue_prompt(state)
        conv["version"] = save_state(conn, conv, state)
        conv["state"] = state
        audit(conn, "citizen", "channel_consent", "channel_conversation", str(conv["id"]), {"channel": "phone_call", "dialect": dialect})
    return twiml(render_voice(conv))


@router.post("/webhooks/twilio/voice/recorded")
def voice_recorded(form: FormData, turn: int = Query(ge=0)):
    with get_conn() as conn:
        conv = call_conversation(conn, form)
    if conv["version"] > turn:
        return twiml(render_voice(conv))
    if not form.get("RecordingSid"):
        return twiml(render_voice(conv))
    return twiml(waiting_twiml(turn))


@router.post("/webhooks/twilio/voice/recording")
def voice_recording(form: FormData, turn: int = Query(ge=0)):
    recording_sid = str(form.get("RecordingSid", ""))
    if not re.fullmatch(r"RE[0-9a-fA-F]{32}", recording_sid):
        raise HTTPException(400, "Invalid recording identifier")
    with get_conn() as conn:
        conv = call_conversation(conn, form)
        status = form.get("RecordingStatus")
        if status in {"completed", "failed", "absent"} and conv["state"].get("consented") and conv["version"] == turn and conv["state"].get("stage") in {"collect", "intake"}:
            enqueue(conn, conv, "recording:" + recording_sid, "recording" if status == "completed" else "recording_failed", {"RecordingSid": recording_sid}, turn)
    return twiml()


@router.post("/webhooks/twilio/voice/input")
def voice_input(form: FormData, turn: int = Query(ge=0)):
    with get_conn() as conn:
        conv = call_conversation(conn, form)
        if conv["version"] != turn:
            return twiml(render_voice(conv))
        if not conv["state"].get("consented") or conv["state"].get("stage") not in {"confirm_content", "location_choice"}:
            return twiml(render_voice(conv))
        digit = str(form.get("Digits", ""))
        allowed = {"1", "2"} if conv["state"].get("stage") == "confirm_content" else {str(i + 1) for i in range(len(conv["state"].get("candidates", [])))} | {"9"}
        if digit not in allowed:
            return twiml(render_voice(conv))
        enqueue(conn, conv, f"voice-input:{form['CallSid']}:{turn}", "message", {"Digits": digit}, turn)
    return twiml(waiting_twiml(turn))


@router.post("/webhooks/twilio/voice/poll")
def voice_poll(form: FormData, turn: int = Query(ge=0), wait: int = Query(0, ge=0, le=100)):
    with get_conn() as conn:
        conv = call_conversation(conn, form)
    return twiml(render_voice(conv) if conv["version"] > turn else waiting_twiml(turn, wait))


@router.get("/webhooks/twilio/audio/{audio_id}.wav")
def voice_audio(audio_id: uuid.UUID, expires: int, token: str):
    if not settings.twilio_enabled or expires < int(time.time()) or expires > int(time.time()) + 1900 or not hmac.compare_digest(token, audio_token(str(audio_id), expires)):
        raise HTTPException(403, "Expired or invalid audio link")
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT audio FROM channel_audio WHERE id = %s AND expires_at > now()", (audio_id,))
        row = cur.fetchone()
    if not row:
        raise HTTPException(404, "Prompt audio expired")
    return Response(bytes(row["audio"]), media_type="audio/wav", headers={"Cache-Control": "private, max-age=60", "X-Content-Type-Options": "nosniff"})


@router.post("/webhooks/twilio/message-status/{outbox_id}")
def message_status(outbox_id: uuid.UUID, form: FormData):
    status = str(form.get("MessageStatus", ""))
    if status not in {"queued", "sending", "sent", "delivered", "read", "failed", "undelivered"}:
        return twiml()
    ranks = {"pending": 0, "sending": 1, "unknown": 1, "queued": 1, "sent": 2, "failed": 3, "undelivered": 3, "delivered": 4, "read": 5}
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("""SELECT o.status, o.message_sid, c.peer, c.sender FROM channel_outbox o
            JOIN channel_conversations c ON c.id = o.conversation_id WHERE o.id = %s FOR UPDATE OF o""", (outbox_id,))
        row = cur.fetchone()
        if not row:
            raise HTTPException(404, "Unknown delivery")
        sid = str(form.get("MessageSid", ""))
        if not SID.fullmatch(sid) or (row["message_sid"] and row["message_sid"] != sid) or form.get("From") != row["sender"] or form.get("To") != row["peer"]:
            raise HTTPException(403, "Delivery participant mismatch")
        if ranks[status] >= ranks.get(row["status"], 0):
            cur.execute("UPDATE channel_outbox SET status = %s, message_sid = %s, error_code = %s, updated_at = now() WHERE id = %s", (status, sid, str(form.get("ErrorCode", ""))[:30], outbox_id))
    return twiml()


@router.get("/channels/status")
def channel_status():
    config = readiness()
    result = {**config, "whatsapp_number": settings.twilio_whatsapp_from[9:] if config["whatsapp_ready"] else None,
              "phone_number": settings.twilio_phone_number if config["voice_ready"] else None,
              "worker_healthy": False, "queue": {}, "outbox": {}}
    if not config["enabled"]:
        return result
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT EXISTS(SELECT 1 FROM channel_worker_health WHERE last_seen_at > now() - interval '120 seconds') AS healthy")
            result["worker_healthy"] = cur.fetchone()["healthy"]
            cur.execute("SELECT status, count(*) AS count FROM channel_events GROUP BY status")
            result["queue"] = {row["status"]: row["count"] for row in cur.fetchall()}
            cur.execute("SELECT status, count(*) AS count FROM channel_outbox GROUP BY status")
            result["outbox"] = {row["status"]: row["count"] for row in cur.fetchall()}
    except Exception:
        result["database_ready"] = False
    return result
