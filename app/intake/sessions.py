"""Conversational intake session management over plain SQL (intake_sessions)."""

import re
import uuid
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app.core.config import settings
from app.core.db import audit
from app.intake.followup import analyze
from app.intake.masking import mask_pii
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


def finalize(
    conn: psycopg.Connection,
    session: dict[str, Any],
    incomplete_reason: str | None = None,
) -> dict[str, Any]:
    """Create the grievance from accumulated session text and close the session."""
    channel = "voice" if session.get("input_mode") == "voice" else "web_chat"
    result = create_grievance(
        conn,
        raw_text=session["accumulated_raw"],
        lat=session["lat"],
        lng=session["lng"],
        channel=channel,
        force_needs_review=bool(incomplete_reason),
        extra_review_reason=incomplete_reason,
    )

    session_id = str(session["id"])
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
    }


def start(
    conn: psycopg.Connection,
    text: str,
    lat: float | None = None,
    lng: float | None = None,
    input_mode: str = "text",
) -> dict[str, Any]:
    """Start a conversational intake session, masking PII and checking completeness."""
    masked_text, findings = mask_pii(text)
    session_id = str(uuid.uuid4())
    lat_present = lat is not None and lng is not None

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
    audit(
        conn,
        actor="citizen",
        action="intake_message",
        entity="intake_session",
        entity_id=session_id,
        detail={"turn": 0, "text": masked_text},
    )

    followup = analyze(masked_text, lat_present)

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
    }


def reply(conn: psycopg.Connection, session_id: str, text: str) -> dict[str, Any]:
    """Process a citizen's follow-up reply, re-analyze, and either ask again or finalize."""
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM intake_sessions WHERE id = %s", (session_id,))
        session = cur.fetchone()

    if not session:
        raise LookupError("Intake session not found")
    if session["status"] != "active":
        raise ValueError("Intake session is already closed")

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
    lat_present = session["lat"] is not None and session["lng"] is not None

    followup = analyze(accumulated_masked, lat_present)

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

    if current_turn >= settings.max_followup_turns:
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

    next_turn = current_turn + 1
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
