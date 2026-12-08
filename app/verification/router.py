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
    from app.access.service import identity
    actor = identity.get()
    if actor and actor['role'] == 'citizen' and kind != 'before':
        raise HTTPException(403, 'Only staff can submit resolution evidence.')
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
            result = citizen_confirm(conn, task_id=task_id, resolved=payload.resolved)
            from app.access.service import identity
            if identity.get() and identity.get()['role'] == 'citizen':
                result = {key: result[key] for key in ('outcome', 'reasons') if key in result}
            return result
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
