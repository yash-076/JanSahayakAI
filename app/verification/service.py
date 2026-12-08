"""Adaptive pre-closure verification combining EXIF metadata, vision AI, and citizen confirmation."""

import math
import uuid
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

import psycopg
from PIL import Image
from psycopg.types.json import Jsonb

from app.core.config import settings
from app.core.db import audit
from app.verification.exif import read_exif
from app.verification.vision import assess


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute distance in meters between two WGS84 points."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _validate_and_save(task_id: int, kind: str, file_bytes: bytes) -> str:
    """Validate image type/size with Pillow and save under uploads/ with a generated name."""
    if kind not in ("before", "after"):
        raise ValueError("kind must be 'before' or 'after'")
    if not file_bytes or len(file_bytes) > settings.max_upload_bytes:
        raise ValueError(
            f"File size must be between 1 byte and {settings.max_upload_bytes} bytes"
        )

    try:
        with Image.open(BytesIO(file_bytes)) as img:
            fmt = (img.format or "").upper()
    except Exception as exc:
        raise ValueError("Uploaded file is not a valid image") from exc

    if fmt not in ("JPEG", "PNG"):
        raise ValueError("Only JPEG and PNG images are supported")

    ext = "jpg" if fmt == "JPEG" else "png"
    upload_dir = Path(settings.uploads_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / f"{task_id}_{kind}_{uuid.uuid4().hex}.{ext}"
    dest.write_bytes(file_bytes)
    return str(dest)


def _check_metadata(
    exif: dict[str, Any],
    g_lat: float | None,
    g_lng: float | None,
    task_created_at: datetime,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Evaluate EXIF GPS proximity and work-window timestamp."""
    ref_now = _ensure_utc(now) if now else datetime.now(timezone.utc)
    created_utc = _ensure_utc(task_created_at)
    reasons: list[str] = []
    failed = False

    exif_lat = exif.get("lat")
    exif_lng = exif.get("lng")
    taken_at = exif.get("taken_at")

    if (
        exif_lat is not None
        and exif_lng is not None
        and g_lat is not None
        and g_lng is not None
    ):
        dist = _haversine_m(exif_lat, exif_lng, g_lat, g_lng)
        if dist > settings.verify_radius_m:
            failed = True
            reasons.append(
                f"Photo GPS is inconsistent with complaint location ({int(dist)}m > {int(settings.verify_radius_m)}m)"
            )

    if taken_at is not None:
        taken_utc = _ensure_utc(taken_at)
        if taken_utc < created_utc or taken_utc > ref_now + timedelta(minutes=5):
            failed = True
            reasons.append("Photo timestamp is inconsistent with repair work window")

    if failed:
        return {"status": "failed", "reasons": reasons, "exif": exif}

    gps_ok = g_lat is None or (exif_lat is not None and exif_lng is not None)
    time_ok = taken_at is not None
    if gps_ok and time_ok:
        return {"status": "ok", "reasons": [], "exif": exif}

    return {
        "status": "inconclusive",
        "reasons": ["Photo EXIF metadata is missing or incomplete (inconclusive)"],
        "exif": exif,
    }


def combine(
    metadata: dict[str, Any],
    vision: dict[str, Any],
    citizen: bool | None,
    urgency: str,
) -> tuple[str, list[str]]:
    """Combine metadata, vision, and citizen signals into approve | review | reopen."""
    if citizen is False:
        return "reopen", ["Citizen reported the issue is not resolved"]

    reasons: list[str] = []
    reasons.extend(metadata.get("reasons", []))
    reasons.extend(vision.get("reasons", []))

    meta_status = metadata.get("status", "inconclusive")
    vision_status = vision.get("status", "inconclusive")

    if meta_status == "failed" or vision_status == "failed":
        return "review", reasons or ["Verification signals are inconsistent and need review"]

    if citizen is None:
        reasons.append("Awaiting citizen confirmation")
        return "review", reasons

    if urgency in ("high", "critical"):
        if meta_status == "ok" and vision_status == "ok":
            return "approve", ["All three verification signals are consistent"]
        if meta_status == "inconclusive" and not metadata.get("reasons"):
            reasons.append("High/critical task requires complete photo metadata")
        return "review", reasons or ["High/critical task needs officer review"]

    # low / normal urgency: metadata may be inconclusive, vision must be ok
    if vision_status == "ok" and meta_status in ("ok", "inconclusive"):
        return "approve", reasons or ["Available verification signals are consistent"]

    return "review", reasons or ["Verification needs officer review"]


def _apply_outcome(
    conn: psycopg.Connection,
    task_id: int,
    grievance_id: int,
    outcome: str,
    signals: dict[str, Any],
    reasons: list[str],
    citizen: bool | None,
    actor: str,
) -> dict[str, Any]:
    """Persist verification row, update task/parent status, and write audit_log."""
    if actor != "citizen" and outcome == "reopen":
        # A photo assessment can contain an old citizen signal. Only a fresh
        # explicit citizen response may reject the current approval episode.
        outcome = "review"
        reasons = [*reasons, "Evidence requires review; current closure decisions use the officer/citizen workflow."]
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO verifications (
                task_id, status, outcome, signals, reasons, citizen_resolved, flags, notes
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id, task_id, outcome, signals, reasons, citizen_resolved, created_at
            """,
            (
                task_id,
                outcome,
                outcome,
                Jsonb(signals),
                Jsonb(reasons),
                citizen,
                Jsonb({"outcome": outcome}),
                "; ".join(reasons),
            ),
        )
        verification = cur.fetchone()

        # Photo/vision assessment never closes work. The human resolution service
        # atomically closes the parent and linked reports after its two-party check.
        if outcome == "approve":
            pass
        elif outcome == "reopen":
            from app.resolution.service import cancel_pending
            cancel_pending(conn, task_id, "verification_flag_requires_fresh_officer_review", reopen=True)
            cur.execute(
                """
                UPDATE tasks
                SET status = 'reopened',
                    needs_review = TRUE,
                    escalation_level = GREATEST(escalation_level, 1)
                WHERE id = %s
                """,
                (task_id,),
            )
        else:  # review
            cur.execute(
                "UPDATE tasks SET needs_review = TRUE WHERE id = %s",
                (task_id,),
            )

    audit(
        conn,
        actor=actor,
        action="verification_evaluated",
        entity="task",
        entity_id=str(task_id),
        detail={"outcome": outcome, "signals": signals, "reasons": reasons},
    )
    return {
        "task_id": task_id,
        "outcome": outcome,
        "reasons": reasons,
        "signals": signals,
        "verification_id": verification["id"],
    }


def submit_evidence(
    conn: psycopg.Connection,
    task_id: int,
    kind: str,
    file_bytes: bytes,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Store uploaded evidence photo and run metadata + vision verification for kind='after'."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT t.id, t.grievance_id, t.category, t.summary, t.urgency, t.created_at,
                   CASE WHEN g.location IS NOT NULL THEN ST_Y(g.location::geometry) ELSE NULL END AS g_lat,
                   CASE WHEN g.location IS NOT NULL THEN ST_X(g.location::geometry) ELSE NULL END AS g_lng
            FROM tasks t
            JOIN grievances g ON g.id = t.grievance_id
            WHERE t.id = %s
            """,
            (task_id,),
        )
        task = cur.fetchone()
    if not task:
        raise LookupError("Task not found")

    saved_path = _validate_and_save(task_id, kind, file_bytes)
    exif = read_exif(file_bytes)

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO evidence (
                grievance_id, task_id, kind, file_path,
                exif_lat, exif_lon, exif_timestamp
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id, kind, file_path, exif_lat, exif_lon, exif_timestamp, created_at
            """,
            (
                task["grievance_id"],
                task_id,
                kind,
                saved_path,
                exif["lat"],
                exif["lng"],
                exif["taken_at"],
            ),
        )
        ev = cur.fetchone()

    audit(
        conn,
        actor="system",
        action="evidence_uploaded",
        entity="task",
        entity_id=str(task_id),
        detail={"evidence_id": ev["id"], "kind": kind},
    )

    if kind == "before":
        return {"evidence": ev, "kind": "before"}

    # kind == "after": run metadata check and vision check
    meta_signal = _check_metadata(
        exif=exif,
        g_lat=task["g_lat"],
        g_lng=task["g_lng"],
        task_created_at=task["created_at"],
        now=now,
    )

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT file_path
            FROM evidence
            WHERE task_id = %s AND kind = 'before'
            ORDER BY id DESC
            LIMIT 1
            """,
            (task_id,),
        )
        before_row = cur.fetchone()

        cur.execute(
            """
            SELECT citizen_resolved
            FROM verifications
            WHERE task_id = %s AND citizen_resolved IS NOT NULL
            ORDER BY id DESC
            LIMIT 1
            """,
            (task_id,),
        )
        cit_row = cur.fetchone()

    before_bytes = None
    if before_row and Path(before_row["file_path"]).exists():
        before_bytes = Path(before_row["file_path"]).read_bytes()

    vision_res = assess(
        task["summary"] or task["category"],
        before_bytes,
        file_bytes,
    )
    vision_ok = (
        vision_res.issue_resolved
        and vision_res.matches_complaint
        and vision_res.same_scene_plausible
        and vision_res.confidence >= settings.review_threshold
    )
    vision_reasons = [] if vision_ok else [f"Vision check needs review: {vision_res.notes}"]
    vision_signal = {
        "status": "ok" if vision_ok else "failed",
        "reasons": vision_reasons,
        "result": vision_res.model_dump(),
    }

    citizen_resolved = cit_row["citizen_resolved"] if cit_row else None
    outcome, reasons = combine(
        metadata=meta_signal,
        vision=vision_signal,
        citizen=citizen_resolved,
        urgency=task["urgency"],
    )

    signals = {
        "metadata": {
            "status": meta_signal["status"],
            "reasons": meta_signal["reasons"],
            "lat": exif["lat"],
            "lng": exif["lng"],
            "taken_at": exif["taken_at"].isoformat() if exif["taken_at"] else None,
        },
        "vision": vision_signal,
        "citizen": citizen_resolved,
    }
    res = _apply_outcome(
        conn,
        task_id=task_id,
        grievance_id=task["grievance_id"],
        outcome=outcome,
        signals=signals,
        reasons=reasons,
        citizen=citizen_resolved,
        actor="system",
    )
    res["evidence"] = ev
    return res


def citizen_confirm(
    conn: psycopg.Connection, task_id: int, resolved: bool
) -> dict[str, Any]:
    """Record citizen confirmation and re-evaluate verification outcome."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, grievance_id, urgency FROM tasks WHERE id = %s",
            (task_id,),
        )
        task = cur.fetchone()
        if not task:
            raise LookupError("Task not found")

        cur.execute(
            """
            SELECT signals
            FROM verifications
            WHERE task_id = %s
            ORDER BY id DESC
            LIMIT 1
            """,
            (task_id,),
        )
        latest = cur.fetchone()

    prev_signals = (latest["signals"] if latest and latest.get("signals") else {}) or {}
    meta_signal = prev_signals.get(
        "metadata", {"status": "inconclusive", "reasons": ["No after-photo uploaded yet"]}
    )
    vision_signal = prev_signals.get(
        "vision", {"status": "inconclusive", "reasons": ["No vision assessment yet"]}
    )

    from app.resolution.service import record_citizen_response
    decision = record_citizen_response(conn, task_id, resolved)
    outcome, reasons = decision["outcome"], decision["reasons"]
    signals = {
        "metadata": meta_signal,
        "vision": vision_signal,
        "citizen": resolved,
    }
    return _apply_outcome(
        conn,
        task_id=task_id,
        grievance_id=task["grievance_id"],
        outcome=outcome,
        signals=signals,
        reasons=reasons,
        citizen=resolved,
        actor="citizen",
    )


def get_verification(conn: psycopg.Connection, task_id: int) -> dict[str, Any] | None:
    """Return latest verification outcome and all evidence rows for a task."""
    with conn.cursor() as cur:
        cur.execute("SELECT id, status FROM tasks WHERE id = %s", (task_id,))
        task = cur.fetchone()
        if not task:
            return None

        cur.execute(
            """
            SELECT id, outcome, signals, reasons, citizen_resolved, notes, created_at
            FROM verifications
            WHERE task_id = %s
            ORDER BY id DESC
            LIMIT 1
            """,
            (task_id,),
        )
        latest = cur.fetchone()

        cur.execute(
            """
            SELECT id, kind, file_path, exif_lat, exif_lon, exif_timestamp, created_at
            FROM evidence
            WHERE task_id = %s
            ORDER BY id ASC
            """,
            (task_id,),
        )
        evidence = list(cur.fetchall())

    return {
        "task_id": task_id,
        "task_status": task["status"],
        "verification": latest,
        "evidence": evidence,
    }
