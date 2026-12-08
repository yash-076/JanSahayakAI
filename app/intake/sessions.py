"""Conversational intake session management over plain SQL (intake_sessions)."""

import re
import uuid
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app.core.config import settings
from app.core.errors import require_location, confirmed_text_location
from app.core.db import audit
from app.intake.followup import analyze
from app.intake.masking import mask_pii
from app.intake.schemas import FollowUp
from app.routing.service import create_grievance

_SKIP_RE = re.compile(
    r"(?i)\b(pata\s*nahi|pata\s*nhi|maloom\s*nahi|malum\s*nahi|nahi\s*pata|skip|don'?t\s*know|do\s*not\s*know|no\s*idea)\b"
    r"|पता\s*नहीं|मालूम\s*नहीं|नहीं\s*पता|छोड़ो"
)


def _is_skip_reply(text: str) -> bool:
    """Return True when the citizen indicates they do not know or want to skip."""
    return bool(_SKIP_RE.search(text))


def _last_asked_field(turns: list[dict[str, Any]]) -> str:
    """Return the primary missing field from the most recent assistant turn."""
    for turn in reversed(turns):
        if turn.get("role") == "assistant" and turn.get("missing_fields"):
            return str(turn["missing_fields"][0])
    return "detail"


def enforce_location(followup: FollowUp, has_pin: bool) -> FollowUp:
    """The location requirement cannot be waived by an LLM, skip, or turn limit."""
    if has_pin:
        if "location" in followup.missing_fields:
            missing = [field for field in followup.missing_fields if field != "location"]
            question = None
            if missing:
                if missing[0] == "urgency_detail":
                    question = "यह समस्या कब से है और कितनी गंभीर है?" if followup.language in {"hi", "hinglish", "awadhi", "bhojpuri"} else "When did this start, and how serious is it?"
                else:
                    question = "कृपया बताएं कि समस्या क्या है।" if followup.language in {"hi", "hinglish", "awadhi", "bhojpuri"} else "Please describe the civic problem."
            return followup.model_copy(update={"complete": not missing, "missing_fields": missing, "next_question": question})
        return followup
    question = "कृपया नक्शे पर पिन लगाएं या अपने संदेश से मिले स्थान की पुष्टि करें।" if followup.language == "hi" else "Please tag a map pin or confirm the place found from your message. An issue location is required."
    if followup.language == "bhojpuri":
        question = "कृपया नक्शा पर पिन लगाईं भा अपना संदेश से मिलल जगह के पुष्टि करीं। समस्या के जगह बतावल जरूरी बा।"
    elif followup.language == "awadhi":
        question = "कृपया नक्शे पर पिन लगाएं या अपने संदेश से मिले स्थान की पुष्टि करें।"
    return followup.model_copy(update={"complete": False, "missing_fields": ["location"], "next_question": question})


def finalize(
    conn: psycopg.Connection,
    session: dict[str, Any],
    incomplete_reason: str | None = None,
) -> dict[str, Any]:
    """Create the grievance from accumulated session text and close the session."""
    if not confirmed_text_location(session.get("location_resolution"), session.get("accumulated_raw", "")):
        require_location(session.get("lat"), session.get("lng"))
    channel = {"voice": "voice", "twilio_voice": "phone_call", "twilio_whatsapp": "whatsapp", "telegram": "telegram"}.get(session.get("input_mode"), "web_chat")
    declared_dialect = (session.get("turns") or [{}])[0].get("dialect")
    result = create_grievance(
        conn,
        raw_text=session["accumulated_raw"],
        lat=session["lat"],
        lng=session["lng"],
        channel=channel,
        force_needs_review=bool(incomplete_reason),
        extra_review_reason=incomplete_reason,
        **({"location_resolution": session["location_resolution"]} if session.get("location_resolution") else {}),
        **({"dialect": declared_dialect} if declared_dialect else {}),
    )

    session_id = str(session["id"])
    if session.get("district"):
        with conn.cursor() as cur:
            cur.execute("UPDATE grievances SET district = %s WHERE public_id = %s", (session["district"], result["public_id"]))
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE intake_sessions
            SET status = 'closed',
                public_id = %s,
                updated_at = now()
            WHERE id = %s
            """,
            (result["public_id"], session_id),
        )

    return {
        "session_id": session_id,
        "done": True,
        "public_id": result["public_id"],
        "tasks": result["tasks"],
        "needs_review": result["needs_review"],
        "departments": result.get("departments", []),
    }


def start(
    conn: psycopg.Connection,
    text: str,
    lat: float | None = None,
    lng: float | None = None,
    input_mode: str = "text",
    district: str | None = None,
    location_resolution: dict | None = None,
    dialect: str | None = None,
) -> dict[str, Any]:
    """Start a conversational intake session, masking PII and checking completeness."""
    masked_text, findings = mask_pii(text)
    session_id = str(uuid.uuid4())
    written_location = confirmed_text_location(location_resolution, text)
    lat_present = (lat is not None and lng is not None) or bool(written_location)

    audit(
        conn,
        actor="system",
        action="pii_masked",
        entity="intake_session",
        entity_id=session_id,
        detail={"findings": findings},
    )

    turns: list[dict[str, Any]] = [
        {"role": "citizen", "text": masked_text, "turn": 0}
    ]
    if dialect:
        turns[0]["dialect"] = dialect
    audit(
        conn,
        actor="citizen",
        action="intake_message",
        entity="intake_session",
        entity_id=session_id,
        detail={"turn": 0, "text": masked_text, **({"dialect": dialect} if dialect else {})},
    )

    followup = enforce_location(analyze(masked_text, lat_present, **({"dialect": dialect} if dialect else {})), lat_present)

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO intake_sessions (
                id, status, turn_count, turns, accumulated_masked,
                accumulated_raw, lat, lng, language, input_mode
            )
            VALUES (%s, 'active', 0, %s, %s, %s, %s, %s, %s, %s)
            RETURNING *
            """,
            (
                session_id,
                Jsonb(turns),
                masked_text,
                text,
                lat,
                lng,
                followup.language,
                input_mode,
            ),
        )
        session = cur.fetchone()

    from app.access.service import own_intake
    own_intake(conn, session_id)
    if district:
        with conn.cursor() as cur:
            cur.execute("UPDATE intake_sessions SET district = %s WHERE id = %s", (district, session_id))
        session["district"] = district

    if location_resolution:
        with conn.cursor() as cur:
            cur.execute("UPDATE intake_sessions SET location_resolution = %s WHERE id = %s", (Jsonb(location_resolution), session_id))
        session["location_resolution"] = location_resolution
        audit(conn, "citizen", "location_confirmed", "intake_session", session_id,
              {"lat": lat, "lng": lng, **location_resolution})

    if followup.complete:
        return finalize(conn, session, incomplete_reason=None)

    turn_count = 1
    turns.append(
        {
            "role": "assistant",
            "text": followup.next_question,
            "missing_fields": followup.missing_fields,
            "turn": turn_count,
        }
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE intake_sessions
            SET turn_count = %s,
                turns = %s,
                updated_at = now()
            WHERE id = %s
            """,
            (turn_count, Jsonb(turns), session_id),
        )

    audit(
        conn,
        actor="ai",
        action="followup_question",
        entity="intake_session",
        entity_id=session_id,
        detail={
            "turn": turn_count,
            "question": followup.next_question,
            "missing_fields": followup.missing_fields,
        },
    )

    return {
        "session_id": session_id,
        "done": False,
        "question": followup.next_question,
        "missing_fields": followup.missing_fields,
        "language": followup.language,
        "location_required": not lat_present,
    }


def reply(conn: psycopg.Connection, session_id: str, text: str, lat: float | None = None,
          lng: float | None = None, district: str | None = None,
          location_resolution: dict | None = None) -> dict[str, Any]:
    """Process a citizen's follow-up reply, re-analyze, and either ask again or finalize."""
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM intake_sessions WHERE id = %s FOR UPDATE", (session_id,))
        session = cur.fetchone()

    if not session:
        raise LookupError("Intake session not found")
    if session["status"] != "active":
        raise ValueError("Intake session is already closed")

    written_location = confirmed_text_location(location_resolution, f"{session['accumulated_raw']}\n{text}")
    if (lat is not None and lng is not None) or written_location:
        resolution = location_resolution or {"source": "user_pin", "precision": "pin"}
        with conn.cursor() as cur:
            cur.execute("UPDATE intake_sessions SET lat = %s, lng = %s, location_resolution = %s WHERE id = %s", (lat, lng, Jsonb(resolution), session_id))
        session.update(lat=lat, lng=lng, location_resolution=resolution)
        audit(conn, "citizen", "location_confirmed", "intake_session", session_id, {"lat": lat, "lng": lng, **resolution})
    if district:
        with conn.cursor() as cur:
            cur.execute("UPDATE intake_sessions SET district = %s WHERE id = %s", (district, session_id))
        session["district"] = district

    masked_text, findings = mask_pii(text)
    audit(
        conn,
        actor="system",
        action="pii_masked",
        entity="intake_session",
        entity_id=session_id,
        detail={"findings": findings},
    )

    turns: list[dict[str, Any]] = list(session["turns"])
    current_turn = int(session["turn_count"])
    turns.append({"role": "citizen", "text": masked_text, "turn": current_turn})

    audit(
        conn,
        actor="citizen",
        action="followup_reply",
        entity="intake_session",
        entity_id=session_id,
        detail={"turn": current_turn, "text": masked_text},
    )

    if _is_skip_reply(masked_text):
        skipped_field = _last_asked_field(turns)
        masked_addition = f"[Citizen skipped {skipped_field}: {masked_text}]"
    else:
        masked_addition = masked_text

    accumulated_masked = f"{session['accumulated_masked']}\n{masked_addition}"
    accumulated_raw = f"{session['accumulated_raw']}\n{text}"
    lat_present = (session["lat"] is not None and session["lng"] is not None) or bool(
        confirmed_text_location(session.get("location_resolution"), accumulated_raw))

    declared_dialect = (session.get("turns") or [{}])[0].get("dialect")
    followup = enforce_location(analyze(accumulated_masked, lat_present, **({"dialect": declared_dialect} if declared_dialect else {})), lat_present)

    session["turns"] = turns
    session["accumulated_masked"] = accumulated_masked
    session["accumulated_raw"] = accumulated_raw
    session["language"] = followup.language

    if followup.complete:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE intake_sessions
                SET turns = %s,
                    accumulated_masked = %s,
                    accumulated_raw = %s,
                    language = %s,
                    updated_at = now()
                WHERE id = %s
                """,
                (
                    Jsonb(turns),
                    accumulated_masked,
                    accumulated_raw,
                    followup.language,
                    session_id,
                ),
            )
        return finalize(conn, session, incomplete_reason=None)

    if current_turn >= settings.max_followup_turns and lat_present:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE intake_sessions
                SET turns = %s,
                    accumulated_masked = %s,
                    accumulated_raw = %s,
                    language = %s,
                    updated_at = now()
                WHERE id = %s
                """,
                (
                    Jsonb(turns),
                    accumulated_masked,
                    accumulated_raw,
                    followup.language,
                    session_id,
                ),
            )
        return finalize(
            conn,
            session,
            incomplete_reason=f"incomplete details after {current_turn} questions",
        )

    next_turn = min(current_turn + 1, settings.max_followup_turns) if not lat_present else current_turn + 1
    turns.append(
        {
            "role": "assistant",
            "text": followup.next_question,
            "missing_fields": followup.missing_fields,
            "turn": next_turn,
        }
    )

    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE intake_sessions
            SET turn_count = %s,
                turns = %s,
                accumulated_masked = %s,
                accumulated_raw = %s,
                language = %s,
                updated_at = now()
            WHERE id = %s
            """,
            (
                next_turn,
                Jsonb(turns),
                accumulated_masked,
                accumulated_raw,
                followup.language,
                session_id,
            ),
        )

    audit(
        conn,
        actor="ai",
        action="followup_question",
        entity="intake_session",
        entity_id=session_id,
        detail={
            "turn": next_turn,
            "question": followup.next_question,
            "missing_fields": followup.missing_fields,
        },
    )

    return {
        "session_id": session_id,
        "done": False,
        "question": followup.next_question,
        "missing_fields": followup.missing_fields,
        "language": followup.language,
        "location_required": not lat_present,
    }


def get_session(conn: psycopg.Connection, session_id: str) -> dict[str, Any] | None:
    """Return masked session turns and metadata for UI resumption."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id AS session_id, status, turn_count, turns,
                   language, input_mode, public_id, created_at, updated_at
            FROM intake_sessions
            WHERE id = %s
            """,
            (session_id,),
        )
        row = cur.fetchone()
    if row:
        row["session_id"] = str(row["session_id"])
    return row
