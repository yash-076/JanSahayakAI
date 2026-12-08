"""Root-cause alert orchestration, persistence, and officer decision handling."""

from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from app.core.db import audit
from app.rootcause.detect import detect_candidates
from app.rootcause.hypothesis import draft
from app.routing.priority import recompute_priority

AI_LABEL = "AI-generated suggestion: officer to confirm"


def _with_ai_label(row: dict[str, Any]) -> dict[str, Any]:
    row["ai_label"] = AI_LABEL
    return row


def run_detection(conn: psycopg.Connection) -> dict[str, Any]:
    """Detect recurring assets, draft AI hypotheses, upsert alerts, and refresh task priorities."""
    candidates = detect_candidates(conn)
    upserted: list[dict[str, Any]] = []

    for cand in candidates:
        hyp = draft(
            asset_ref=cand["asset_ref"],
            category=cand["category"],
            masked_summaries=cand["masked_summaries"],
            repair_history=cand["repair_history"],
        )
        evidence_summary = {
            "kind": cand["kind"],
            "repeat_repairs": cand["repeat_repairs"],
            "unique_complaints": cand["unique_complaints"],
            "citizens_affected": cand["citizens_affected"],
            "max_urgency": cand["max_urgency"],
            "repair_history": cand["repair_history"],
        }

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO root_cause_alerts (
                    ward_id, category, asset_ref, score, summary,
                    hypothesis, recommendation, caveats, confidence,
                    location, evidence_summary, status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending')
                ON CONFLICT (asset_ref, category) WHERE asset_ref IS NOT NULL
                DO UPDATE SET
                    ward_id = EXCLUDED.ward_id,
                    score = EXCLUDED.score,
                    summary = EXCLUDED.summary,
                    hypothesis = EXCLUDED.hypothesis,
                    recommendation = EXCLUDED.recommendation,
                    caveats = EXCLUDED.caveats,
                    confidence = EXCLUDED.confidence,
                    location = COALESCE(EXCLUDED.location, root_cause_alerts.location),
                    evidence_summary = EXCLUDED.evidence_summary,
                    status = CASE
                        WHEN root_cause_alerts.status IN ('accepted', 'rejected')
                        THEN root_cause_alerts.status
                        ELSE 'pending'
                    END
                RETURNING id, ward_id, category, asset_ref, score, summary,
                          hypothesis, recommendation, caveats, confidence,
                          evidence_summary, status, created_at
                """,
                (
                    cand["ward_id"],
                    cand["category"],
                    cand["asset_ref"],
                    cand["score"],
                    hyp.probable_cause,
                    hyp.probable_cause,
                    hyp.recommendation,
                    hyp.caveats,
                    hyp.confidence,
                    cand["location"],
                    Jsonb(evidence_summary),
                ),
            )
            alert = _with_ai_label(cur.fetchone())

        audit(
            conn,
            actor="ai",
            action="rootcause_detected",
            entity="root_cause_alert",
            entity_id=str(alert["id"]),
            detail={
                "asset_ref": cand["asset_ref"],
                "category": cand["category"],
                "score": cand["score"],
                "confidence": hyp.confidence,
                "ai_label": AI_LABEL,
            },
        )

        for tid in cand["open_task_ids"]:
            recompute_priority(conn, tid)

        upserted.append(alert)

    return {"alerts_upserted": len(upserted), "alerts": upserted}


def list_alerts(
    conn: psycopg.Connection, status: str | None = None
) -> list[dict[str, Any]]:
    """List root-cause alerts sorted by score DESC."""
    with conn.cursor() as cur:
        if status:
            cur.execute(
                """
                SELECT id, ward_id, category, asset_ref, score, summary,
                       hypothesis, recommendation, caveats, confidence,
                       evidence_summary, status, decided_by, decision_note,
                       decided_at, created_at
                FROM root_cause_alerts
                WHERE status = %s
                ORDER BY score DESC NULLS LAST, id DESC
                """,
                (status,),
            )
        else:
            cur.execute(
                """
                SELECT id, ward_id, category, asset_ref, score, summary,
                       hypothesis, recommendation, caveats, confidence,
                       evidence_summary, status, decided_by, decision_note,
                       decided_at, created_at
                FROM root_cause_alerts
                ORDER BY score DESC NULLS LAST, id DESC
                """
            )
        rows = list(cur.fetchall())
    return [_with_ai_label(r) for r in rows]


def decide_alert(
    conn: psycopg.Connection,
    alert_id: int,
    decision: str,
    officer: str,
    note: str = "",
) -> dict[str, Any]:
    """Record officer accept/reject decision on an AI-drafted root-cause alert."""
    decision_norm = decision.strip().lower()
    if decision_norm not in ("accept", "reject"):
        raise ValueError("decision must be 'accept' or 'reject'")

    new_status = "accepted" if decision_norm == "accept" else "rejected"
    actor = f"officer:{officer.strip()}"

    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE root_cause_alerts
            SET status = %s,
                decided_by = %s,
                decision_note = %s,
                decided_at = now()
            WHERE id = %s
            RETURNING id, ward_id, category, asset_ref, score, summary,
                      hypothesis, recommendation, caveats, confidence,
                      status, decided_by, decision_note, decided_at
            """,
            (new_status, actor, note.strip(), alert_id),
        )
        alert = cur.fetchone()
        if not alert:
            raise LookupError("Root-cause alert not found")

        cur.execute(
            """
            SELECT t.id
            FROM tasks t
            JOIN grievances g ON g.id = t.grievance_id
            WHERE t.status != 'closed'
              AND t.category = %s
              AND (%s::integer IS NULL OR g.ward_id = %s)
            """,
            (alert["category"], alert["ward_id"], alert["ward_id"]),
        )
        affected_task_ids = [int(r["id"]) for r in cur.fetchall()]

    audit(
        conn,
        actor=actor,
        action=f"rootcause_{new_status}",
        entity="root_cause_alert",
        entity_id=str(alert_id),
        detail={"decision": decision_norm, "note": note.strip()},
    )

    for tid in affected_task_ids:
        recompute_priority(conn, tid)

    return _with_ai_label(alert)
