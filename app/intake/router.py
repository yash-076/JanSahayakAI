"""FastAPI routes for grievance intake, lookup, review queue, and rerouting."""

from typing import Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, model_validator

from app.core.config import settings
from app.core.db import get_conn
from app.intake.sessions import get_session, reply as reply_session, start as start_session
from app.intake.stt import transcribe
from app.intake.tts import synthesize
from app.intake.photo import analyze_photo
from app.intake.schemas import SpokenDialect
from app.intake.location import resolve_location
from app.core.errors import AIServiceUnavailable, require_location
from app.routing.service import (
    create_grievance,
    get_grievance_by_public_id,
    get_review_queue,
    reroute_task,
)

router = APIRouter()


class LocationRequest(BaseModel):
    text: str = Field(min_length=1, max_length=20000, pattern=r"\S")
    district: str | None = Field(default=None, max_length=100)


@router.post("/location/resolve")
def locate_issue(payload: LocationRequest) -> dict[str, Any]:
    """Extract a grounded issue location from typed text or a corrected transcript."""
    try:
        return resolve_location(payload.text, payload.district)
    except AIServiceUnavailable:
        return {"status": "unavailable", "candidates": [], "message": "Automatic location lookup is temporarily unavailable. Please add a map pin to continue."}


class LocationConfirmation(BaseModel):
    source: Literal["user_pin", "confirmed_geocoder", "confirmed_text"]
    source_phrases: list[str] = Field(default_factory=list, max_length=6)
    precision: Literal["pin", "landmark", "street", "area", "city", "district", "unknown"]
    label: str = Field(default="", max_length=500)
    provider: str = Field(default="", max_length=100)
    query: str = Field(default="", max_length=300)
    osm_id: str = Field(default="", max_length=50)


class LocatedRequest(BaseModel):
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    district: str | None = Field(default=None, max_length=100)
    location_resolution: LocationConfirmation | None = None

    @model_validator(mode="after")
    def paired_coordinates(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Latitude and longitude must be provided together.")
        if self.location_resolution and self.location_resolution.source == "confirmed_text":
            if self.lat is not None or self.location_resolution.precision != "unknown" or not self.location_resolution.source_phrases:
                raise ValueError("A written address must retain unknown map precision and no coordinates.")
        elif self.location_resolution and self.lat is None:
            raise ValueError("A confirmed location requires coordinates.")
        if self.location_resolution and self.location_resolution.source == "confirmed_geocoder" and self.location_resolution.precision == "pin":
            raise ValueError("A geocoder suggestion must retain its map precision.")
        return self


@router.post("/intake/photo/analyze")
def photo_intake(
    image: UploadFile = File(...),
    caption: str = Form(default="", max_length=2000),
    language: Literal["hi", "en"] = Form(default="hi"),
) -> dict[str, Any]:
    """Analyze a photo into an editable draft before using the normal intake pipeline."""
    try:
        content = image.file.read(settings.max_upload_bytes + 1)
        result = analyze_photo(content, caption, language)
        return {**result.model_dump(), "requires_confirmation": True}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/speech/transcribe")
def preview_transcript(
    audio: UploadFile = File(...),
    language_hint: Literal["hi", "en"] = Form(default="hi"),
    dialect: SpokenDialect = Form(default="hi"),
) -> dict[str, Any]:
    """Always let the citizen confirm or correct a transcript before submission."""
    try:
        effective_hint = "hi" if dialect in {"awadhi", "bhojpuri", "hinglish"} else "en" if dialect == "en" else language_hint
        result = transcribe(audio.file.read(settings.stt_max_bytes + 1), audio.filename or "complaint.webm", effective_hint)
        return {**result, "requires_confirmation": True, "dialect": dialect,
                "dialect_validation": "not_evaluated" if dialect in {"awadhi", "bhojpuri"} else "provider_transcription",
                "transcription_language_hint": effective_hint}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class SpeechRequest(BaseModel):
    """Short assistant reply to read aloud."""

    text: str = Field(min_length=1, max_length=2500, pattern=r"\S")
    language: SpokenDialect = "hi"


@router.post("/speech/synthesize")
def spoken_reply(payload: SpeechRequest) -> Response:
    """Return Sarvam-generated WAV audio without exposing API credentials."""
    return Response(
        content=synthesize(payload.text, payload.language),
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )


class GrievanceCreateRequest(BaseModel):
    """Request payload for submitting a new citizen grievance."""

    text: str = Field(min_length=1, max_length=10000, pattern=r"\S")
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    location_text: str | None = None
    channel: str = "web"


class TaskRerouteRequest(BaseModel):
    """Request payload for officer task rerouting."""

    department_code: str = Field(min_length=1)
    officer: str = Field(min_length=1)


class IntakeStartRequest(LocatedRequest):
    """Request payload for starting a conversational intake session."""

    text: str = Field(min_length=1, max_length=10000, pattern=r"\S")
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    input_mode: Literal["text", "voice"] = "text"
    district: str | None = Field(default=None, max_length=100)
    dialect: SpokenDialect | None = None


class IntakeReplyRequest(LocatedRequest):
    """Request payload for replying to a follow-up question."""

    text: str = Field(min_length=1, max_length=10000, pattern=r"\S")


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
            **({"district": payload.district} if payload.district else {}),
            **({"location_resolution": payload.location_resolution.model_dump()} if payload.location_resolution else {}),
            **({"dialect": payload.dialect} if payload.dialect else {}),
        )


@router.post("/intake/{session_id}/reply")
def intake_reply(session_id: str, payload: IntakeReplyRequest) -> dict[str, Any]:
    """Submit a follow-up reply to an active intake session."""
    with get_conn() as conn:
        try:
            options = {}
            if payload.lat is not None:
                options.update(lat=payload.lat, lng=payload.lng)
            if payload.district:
                options["district"] = payload.district
            if payload.location_resolution:
                options["location_resolution"] = payload.location_resolution.model_dump()
            return reply_session(conn, session_id=session_id, text=payload.text, **options)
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
    require_location(lat, lng)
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
    require_location(payload.lat, payload.lng)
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
