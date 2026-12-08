"""FastAPI routes for pre-closure evidence upload, citizen confirmation, and verification status."""

from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app.core.db import get_conn
from app.verification.service import citizen_confirm, get_verification, submit_evidence

router = APIRouter()


class CitizenConfirmRequest(BaseModel):
    """Request payload for citizen resolution confirmation."""

    resolved: bool


@router.post("/tasks/{task_id}/evidence")
async def upload_evidence(
    task_id: int,
    kind: str = Form(...),
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """Upload a before/after photo and evaluate verification when kind='after'."""
    file_bytes = await file.read()
    with get_conn() as conn:
        try:
            return submit_evidence(conn, task_id=task_id, kind=kind, file_bytes=file_bytes)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/tasks/{task_id}/citizen-confirm")
def confirm_by_citizen(
    task_id: int, payload: CitizenConfirmRequest
) -> dict[str, Any]:
    """Record citizen confirmation (resolved=true/false) and update task outcome."""
    with get_conn() as conn:
        try:
            return citizen_confirm(conn, task_id=task_id, resolved=payload.resolved)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/tasks/{task_id}/verification")
def read_verification(task_id: int) -> dict[str, Any]:
    """Get the latest verification outcome and evidence list for a task."""
    with get_conn() as conn:
        data = get_verification(conn, task_id)
    if not data:
        raise HTTPException(status_code=404, detail="Task not found")
    return data
