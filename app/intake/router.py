"""FastAPI routes for grievance intake, lookup, review queue, and rerouting."""

from typing import Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.db import get_conn
from app.intake.sessions import get_session, reply as reply_session, start as start_session
from app.intake.stt import transcribe
from app.routing.service import (
    create_grievance,
    get_grievance_by_public_id,
    get_review_queue,
    reroute_task,
)

router = APIRouter()


class GrievanceCreateRequest(BaseModel):
    """Request payload for submitting a new citizen grievance."""

    text: str = Field(min_length=1)
    lat: float | None = None
    lng: float | None = None
    location_text: str | None = None
    channel: str = "web"


class TaskRerouteRequest(BaseModel):
    """Request payload for officer task rerouting."""

    department_code: str = Field(min_length=1)
    officer: str = Field(min_length=1)


class IntakeStartRequest(BaseModel):
    """Request payload for starting a conversational intake session."""

    text: str = Field(min_length=1)
    lat: float | None = None
    lng: float | None = None
    input_mode: Literal["text", "voice"] = "text"


class IntakeReplyRequest(BaseModel):
    """Request payload for replying to a follow-up question."""

    text: str = Field(min_length=1)


@router.post("/intake/start")
def intake_start(payload: IntakeStartRequest) -> dict[str, Any]:
    """Start a conversational intake session."""
    with get_conn() as conn:
        return start_session(
            conn,
            text=payload.text,
            lat=payload.lat,
            lng=payload.lng,
            input_mode=payload.input_mode,
        )


@router.post("/intake/{session_id}/reply")
def intake_reply(session_id: str, payload: IntakeReplyRequest) -> dict[str, Any]:
    """Submit a follow-up reply to an active intake session."""
    with get_conn() as conn:
        try:
            return reply_session(conn, session_id=session_id, text=payload.text)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/intake/{session_id}")
def intake_get(session_id: str) -> dict[str, Any]:
    """Fetch masked turns and status for an intake session."""
    with get_conn() as conn:
        session = get_session(conn, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Intake session not found")
    return session


@router.post("/intake/start-audio")
async def intake_start_audio(
    audio: UploadFile = File(...),
    lat: float | None = Form(default=None),
    lng: float | None = Form(default=None),
    language_hint: str | None = Form(default=None),
) -> dict[str, Any]:
    """Transcribe voice complaint and start a conversational intake session."""
    audio_bytes = await audio.read()
    try:
        stt_res = transcribe(
            audio_bytes,
            filename=audio.filename or "audio.webm",
            language_hint=language_hint,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    text = stt_res["text"]
    confidence = float(stt_res["confidence"])
    if confidence < settings.stt_review_threshold:
        return {
            "needs_confirmation": True,
            "transcript": text,
            "language": stt_res["language"],
            "confidence": confidence,
        }

    with get_conn() as conn:
        result = start_session(
            conn,
            text=text,
            lat=lat,
            lng=lng,
            input_mode="voice",
        )
    result["transcript"] = text
    result["needs_confirmation"] = False
    result["stt_confidence"] = confidence
    return result


@router.post("/intake/{session_id}/reply-audio")
async def intake_reply_audio(
    session_id: str,
    audio: UploadFile = File(...),
    language_hint: str | None = Form(default=None),
) -> dict[str, Any]:
    """Transcribe voice reply and advance the conversational intake session."""
    audio_bytes = await audio.read()
    try:
        stt_res = transcribe(
            audio_bytes,
            filename=audio.filename or "audio.webm",
            language_hint=language_hint,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    text = stt_res["text"]
    confidence = float(stt_res["confidence"])
    if confidence < settings.stt_review_threshold:
        return {
            "session_id": session_id,
            "needs_confirmation": True,
            "transcript": text,
            "language": stt_res["language"],
            "confidence": confidence,
        }

    with get_conn() as conn:
        try:
            result = reply_session(conn, session_id=session_id, text=text)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    result["transcript"] = text
    result["needs_confirmation"] = False
    result["stt_confidence"] = confidence
    return result


@router.post("/grievance/audio")
async def submit_grievance_audio(
    audio: UploadFile = File(...),
    lat: float | None = Form(default=None),
    lng: float | None = Form(default=None),
    location_text: str | None = Form(default=None),
    language_hint: str | None = Form(default=None),
) -> dict[str, Any]:
    """Transcribe one-shot voice complaint and create a grievance without follow-ups."""
    audio_bytes = await audio.read()
    try:
        stt_res = transcribe(
            audio_bytes,
            filename=audio.filename or "audio.webm",
            language_hint=language_hint,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    text = stt_res["text"]
    confidence = float(stt_res["confidence"])
    low_conf = confidence < settings.stt_review_threshold

    with get_conn() as conn:
        result = create_grievance(
            conn,
            raw_text=text or "[inaudible]",
            lat=lat,
            lng=lng,
            location_text=location_text,
            channel="voice",
            force_needs_review=low_conf,
            extra_review_reason="low-confidence transcript" if low_conf else None,
        )
    result["transcript"] = text
    result["stt_confidence"] = confidence
    return result


@router.post("/grievance")
def submit_grievance(payload: GrievanceCreateRequest) -> dict[str, Any]:
    """Submit a grievance, mask PII, extract issues, and route tasks."""
    with get_conn() as conn:
        return create_grievance(
            conn,
            raw_text=payload.text,
            lat=payload.lat,
            lng=payload.lng,
            location_text=payload.location_text,
            channel=payload.channel,
        )


@router.get("/grievance/{public_id}")
def read_grievance(public_id: str) -> dict[str, Any]:
    """Fetch a grievance and its child tasks by public_id."""
    with get_conn() as conn:
        grievance = get_grievance_by_public_id(conn, public_id)
    if not grievance:
        raise HTTPException(status_code=404, detail="Grievance not found")
    return grievance


@router.get("/review-queue")
def list_review_queue() -> list[dict[str, Any]]:
    """List grievances flagged for human review."""
    with get_conn() as conn:
        return get_review_queue(conn)


@router.post("/tasks/{task_id}/reroute")
def reroute_task_endpoint(
    task_id: int, payload: TaskRerouteRequest
) -> dict[str, Any]:
    """Reroute a task to a valid department and log the officer action."""
    with get_conn() as conn:
        try:
            updated = reroute_task(
                conn,
                task_id=task_id,
                department_code=payload.department_code,
                officer=payload.officer,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Task not found")
    return updated
