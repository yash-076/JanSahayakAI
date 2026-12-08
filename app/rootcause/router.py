"""FastAPI routes for root-cause recurrence detection and officer confirmation."""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.db import get_conn
from app.rootcause.service import decide_alert, list_alerts, run_detection

router = APIRouter()


class AlertDecisionRequest(BaseModel):
    """Officer decision payload for an AI-drafted root-cause alert."""

    decision: Literal["accept", "reject"]
    officer: str = Field(min_length=1)
    note: str = ""


@router.post("/rootcause/run")
def trigger_rootcause_detection() -> dict[str, Any]:
    """Run recurrence detection and draft AI root-cause alerts."""
    with get_conn() as conn:
        return run_detection(conn)


@router.get("/rootcause/alerts")
def get_rootcause_alerts(
    status: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    """List root-cause alerts labeled as AI-generated suggestions."""
    with get_conn() as conn:
        return list_alerts(conn, status=status)


@router.post("/rootcause/alerts/{alert_id}/decision")
def decide_rootcause_alert(
    alert_id: int, payload: AlertDecisionRequest
) -> dict[str, Any]:
    """Accept or reject an AI-drafted root-cause alert and log the officer decision."""
    with get_conn() as conn:
        try:
            return decide_alert(
                conn,
                alert_id=alert_id,
                decision=payload.decision,
                officer=payload.officer,
                note=payload.note,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
