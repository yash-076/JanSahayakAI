"""Recurrence detection over repairs and complaints using plain parameterized SQL."""

from typing import Any

import psycopg

from app.core.config import settings

_URGENCY_RANK = {"low": 1.0, "normal": 2.0, "high": 3.0, "critical": 4.0}


def compute_recurrence_score(
    repeat_repairs: int,
    unique_complaints: int,
    citizens_affected: int,
    max_urgency: str,
) -> float:
    """Compute weighted recurrence score from config weights."""
    w = settings.rc_weights
    urg_val = _URGENCY_RANK.get(max_urgency, 2.0)
    score = (
        repeat_repairs * float(w.get("repeat_repairs", 3.0))
        + unique_complaints * float(w.get("unique_complaints", 1.0))
        + citizens_affected * float(w.get("citizens_affected", 1.5))
        + urg_val * float(w.get("max_urgency", 1.0))
    )
    return round(score, 4)


def detect_candidates(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Find repeat-after-repair assets (>=2 repairs followed by complaints) and 3x frequency spikes."""
    candidates: list[dict[str, Any]] = []

    with conn.cursor() as cur:
        # 1) Repeat-after-repair per asset_ref + category
        cur.execute(
            """
            SELECT r.id AS repair_id,
                   r.asset_ref,
                   r.category,
                   r.location,
                   COALESCE(r.repaired_at, r.completed_at, r.created_at) AS repaired_at,
                   t.id AS task_id,
                   t.grievance_id,
                   t.urgency,
                   t.summary,
                   t.status AS task_status,
                   g.ward_id
            FROM repairs r
            JOIN tasks t
              ON t.category = r.category
             AND t.created_at > COALESCE(r.repaired_at, r.completed_at, r.created_at)
             AND t.created_at <= COALESCE(r.repaired_at, r.completed_at, r.created_at)
                                 + (%s * INTERVAL '1 day')
            JOIN grievances g ON g.id = t.grievance_id
            WHERE r.asset_ref IS NOT NULL
              AND r.category IS NOT NULL
              AND r.location IS NOT NULL
              AND g.location IS NOT NULL
              AND ST_DWithin(g.location, r.location, %s)
            ORDER BY r.asset_ref, r.category, repaired_at, t.id
            """,
            (settings.rc_window_days, settings.rc_radius_m),
        )
        rows = list(cur.fetchall())

        grouped: dict[tuple[str, str], dict[str, Any]] = {}
        for row in rows:
            key = (row["asset_ref"], row["category"])
            grp = grouped.setdefault(
                key,
                {
                    "asset_ref": row["asset_ref"],
                    "category": row["category"],
                    "location": row["location"],
                    "ward_id": row["ward_id"],
                    "repairs_with_followups": set(),
                    "repair_history": {},
                    "task_ids": set(),
                    "open_task_ids": set(),
                    "grievance_ids": set(),
                    "summaries": [],
                    "max_urgency": "low",
                    "kind": "repeat_after_repair",
                },
            )
            rid = int(row["repair_id"])
            grp["repairs_with_followups"].add(rid)
            grp["repair_history"][rid] = {
                "repair_id": rid,
                "repaired_at": str(row["repaired_at"]),
            }
            tid = int(row["task_id"])
            if tid not in grp["task_ids"]:
                grp["task_ids"].add(tid)
                if row["summary"]:
                    grp["summaries"].append(row["summary"])
            if row["task_status"] != "closed":
                grp["open_task_ids"].add(tid)
            grp["grievance_ids"].add(int(row["grievance_id"]))
            if _URGENCY_RANK.get(row["urgency"], 0) > _URGENCY_RANK.get(
                grp["max_urgency"], 0
            ):
                grp["max_urgency"] = row["urgency"]

        for grp in grouped.values():
            repeat_count = len(grp["repairs_with_followups"])
            if repeat_count < 2:
                continue
            unique_complaints = len(grp["task_ids"])
            citizens_affected = len(grp["grievance_ids"])
            score = compute_recurrence_score(
                repeat_repairs=repeat_count,
                unique_complaints=unique_complaints,
                citizens_affected=citizens_affected,
                max_urgency=grp["max_urgency"],
            )
            candidates.append(
                {
                    "asset_ref": grp["asset_ref"],
                    "category": grp["category"],
                    "ward_id": grp["ward_id"],
                    "location": grp["location"],
                    "kind": "repeat_after_repair",
                    "repeat_repairs": repeat_count,
                    "unique_complaints": unique_complaints,
                    "citizens_affected": citizens_affected,
                    "max_urgency": grp["max_urgency"],
                    "score": score,
                    "masked_summaries": grp["summaries"][:10],
                    "repair_history": list(grp["repair_history"].values()),
                    "open_task_ids": sorted(grp["open_task_ids"]),
                }
            )

        # 2) Frequency spike: ward+category complaints >= 3x ward average over 30 days
        cur.execute(
            """
            WITH ward_counts AS (
                SELECT g.ward_id, t.category,
                       COUNT(t.id) AS cnt,
                       COUNT(DISTINCT g.id) AS citizens,
                       ARRAY_AGG(t.summary ORDER BY t.id) FILTER (WHERE t.summary IS NOT NULL) AS summaries,
                       ARRAY_AGG(t.id ORDER BY t.id) FILTER (WHERE t.status != 'closed') AS open_ids
                FROM tasks t
                JOIN grievances g ON g.id = t.grievance_id
                WHERE g.ward_id IS NOT NULL
                  AND t.created_at >= now() - INTERVAL '30 days'
                GROUP BY g.ward_id, t.category
            ),
            cat_avg AS (
                SELECT category, AVG(cnt) AS avg_cnt
                FROM ward_counts
                GROUP BY category
            )
            SELECT w.ward_id, w.category, w.cnt, w.citizens,
                   w.summaries, w.open_ids, a.avg_cnt
            FROM ward_counts w
            JOIN cat_avg a ON a.category = w.category
            WHERE a.avg_cnt > 0 AND w.cnt >= (3.0 * a.avg_cnt)
            """
        )
        for spike in cur.fetchall():
            asset_ref = f"WARD-{spike['ward_id']}-{spike['category']}"
            if any(
                c["asset_ref"] == asset_ref and c["category"] == spike["category"]
                for c in candidates
            ):
                continue
            score = compute_recurrence_score(
                repeat_repairs=0,
                unique_complaints=int(spike["cnt"]),
                citizens_affected=int(spike["citizens"]),
                max_urgency="high",
            )
            candidates.append(
                {
                    "asset_ref": asset_ref,
                    "category": spike["category"],
                    "ward_id": spike["ward_id"],
                    "location": None,
                    "kind": "frequency_spike",
                    "repeat_repairs": 0,
                    "unique_complaints": int(spike["cnt"]),
                    "citizens_affected": int(spike["citizens"]),
                    "max_urgency": "high",
                    "score": score,
                    "masked_summaries": (spike["summaries"] or [])[:10],
                    "repair_history": [],
                    "open_task_ids": list(spike["open_ids"] or []),
                }
            )

    return sorted(candidates, key=lambda c: c["score"], reverse=True)
