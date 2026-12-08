"""Geo-semantic duplicate clustering service using PostGIS and pgvector."""

from typing import Any

import psycopg

from app.clusters.embed import embed_text, format_vector
from app.core.config import settings
from app.core.db import audit
from app.routing.priority import recompute_priority


def assign_cluster(conn: psycopg.Connection, task_id: int, prepared_embedding: list[float] | None = None) -> dict[str, Any]:
    """Embed task text, find geo-semantic duplicates, link into a cluster, and refresh priorities."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT t.id, t.category, t.summary, t.department_code,
                   t.cluster_id, t.created_at,
                   (t.embedding IS NOT NULL) AS has_embedding,
                   t.embedding::text AS embedding_text,
                   g.ward_id, g.location, g.location_resolution
            FROM tasks t
            JOIN grievances g ON g.id = t.grievance_id
            WHERE t.id = %s
            """,
            (task_id,),
        )
        task = cur.fetchone()
        if not task:
            raise LookupError(f"Task {task_id} not found")

        if not task["has_embedding"]:
            text_to_embed = f"{task['category']}: {task['summary'] or ''}".strip()
            vec_str = format_vector(prepared_embedding if prepared_embedding is not None else embed_text(text_to_embed))
            cur.execute(
                "UPDATE tasks SET embedding = %s::vector WHERE id = %s",
                (vec_str, task_id),
            )
        else:
            vec_str = task["embedding_text"]

        if task["location"] is None:
            return {"task_id": task_id, "cluster_id": None, "reason": "no_location"}

        if (task.get("location_resolution") or {}).get("precision", "pin") not in {"pin", "landmark"}:
            return {"task_id": task_id, "cluster_id": None, "reason": "approximate_location"}

        cur.execute(
            """
            SELECT t2.id, t2.cluster_id,
                   (t2.embedding <=> %s::vector) AS distance
            FROM tasks t2
            JOIN grievances g2 ON g2.id = t2.grievance_id
            WHERE t2.id != %s
              AND t2.category = %s
              AND t2.created_at >= %s - (%s * INTERVAL '1 day')
              AND g2.location IS NOT NULL
              AND COALESCE(g2.location_resolution->>'precision', 'pin') IN ('pin', 'landmark')
              AND ST_DWithin(g2.location, %s::geography, %s)
              AND t2.embedding IS NOT NULL
              AND (t2.embedding <=> %s::vector) < %s
            ORDER BY (t2.embedding <=> %s::vector) ASC
            """,
            (
                vec_str,
                task_id,
                task["category"],
                task["created_at"],
                settings.cluster_window_days,
                task["location"],
                settings.cluster_radius_m,
                vec_str,
                settings.cluster_max_distance,
                vec_str,
            ),
        )
        candidates = list(cur.fetchall())

        if not candidates:
            return {"task_id": task_id, "cluster_id": None}

        existing = next(
            (c["cluster_id"] for c in candidates if c["cluster_id"] is not None),
            None,
        )
        if existing is not None:
            cluster_id = int(existing)
            cur.execute(
                "UPDATE tasks SET cluster_id = %s WHERE id = %s",
                (cluster_id, task_id),
            )
        else:
            best = candidates[0]
            cur.execute(
                """
                INSERT INTO clusters (title, category, department_code, ward_id, status)
                VALUES (%s, %s, %s, %s, 'open')
                RETURNING id
                """,
                (
                    task["summary"] or task["category"],
                    task["category"],
                    task["department_code"],
                    task["ward_id"],
                ),
            )
            cluster_id = int(cur.fetchone()["id"])
            cur.execute(
                "UPDATE tasks SET cluster_id = %s WHERE id = ANY(%s)",
                (cluster_id, [task_id, best["id"]]),
            )

        cur.execute(
            """
            UPDATE clusters
            SET centroid = (
                SELECT ST_Centroid(ST_Collect(g.location::geometry))::geography
                FROM tasks t
                JOIN grievances g ON g.id = t.grievance_id
                WHERE t.cluster_id = %s AND g.location IS NOT NULL
            )
            WHERE id = %s
            """,
            (cluster_id, cluster_id),
        )

        cur.execute(
            "SELECT id FROM tasks WHERE cluster_id = %s ORDER BY id",
            (cluster_id,),
        )
        cluster_task_ids = [int(r["id"]) for r in cur.fetchall()]

    audit(
        conn,
        actor="system",
        action="clustered",
        entity="task",
        entity_id=str(task_id),
        detail={
            "cluster_id": cluster_id,
            "matched_tasks": [
                {
                    "task_id": c["id"],
                    "distance": round(float(c["distance"]), 4),
                    "similarity": round(1.0 - float(c["distance"]), 4),
                }
                for c in candidates
            ],
        },
    )

    for tid in cluster_task_ids:
        recompute_priority(conn, tid)

    return {
        "task_id": task_id,
        "cluster_id": cluster_id,
        "matched": len(candidates),
    }


def list_clusters(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """List all clusters with size, centroid coordinates, and sample summaries."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.id, c.category, c.department_code, c.status,
                   COUNT(t.id)::int AS size,
                   CASE
                       WHEN c.centroid IS NOT NULL THEN json_build_object(
                           'lat', ST_Y(c.centroid::geometry),
                           'lng', ST_X(c.centroid::geometry)
                       )
                       ELSE NULL
                   END AS centroid,
                   COALESCE(
                       (ARRAY_AGG(t.summary ORDER BY t.id) FILTER (WHERE t.summary IS NOT NULL))[1:3],
                       ARRAY[]::text[]
                   ) AS sample_summaries
            FROM clusters c
            LEFT JOIN tasks t ON t.cluster_id = c.id
            GROUP BY c.id
            ORDER BY size DESC, c.id DESC
            """
        )
        return list(cur.fetchall())


def get_cluster(conn: psycopg.Connection, cluster_id: int) -> dict[str, Any] | None:
    """Return cluster metadata and all linked tasks with their individual public_ids."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.id, c.title, c.category, c.department_code, c.status,
                   CASE
                       WHEN c.centroid IS NOT NULL THEN json_build_object(
                           'lat', ST_Y(c.centroid::geometry),
                           'lng', ST_X(c.centroid::geometry)
                       )
                       ELSE NULL
                   END AS centroid,
                   c.created_at
            FROM clusters c
            WHERE c.id = %s
            """,
            (cluster_id,),
        )
        cluster = cur.fetchone()
        if not cluster:
            return None

        cur.execute(
            """
            SELECT g.public_id, t.id AS task_id, t.suffix, t.status,
                   t.category, t.department_code, t.urgency, t.summary,
                   t.priority_score
            FROM tasks t
            JOIN grievances g ON g.id = t.grievance_id
            WHERE t.cluster_id = %s
            ORDER BY t.id
            """,
            (cluster_id,),
        )
        cluster["tasks"] = list(cur.fetchall())
        cluster["size"] = len(cluster["tasks"])
    return cluster


def update_cluster_status(
    conn: psycopg.Connection,
    cluster_id: int,
    status: str,
    officer: str,
) -> dict[str, Any] | None:
    """Propagate a cluster's work-order status to all linked tasks and log one audit entry."""
    if status == "closed":
        raise ValueError("Close parent work through officer approval and citizen verification or its 48-hour deadline before closing a cluster.")
    from app.resolution.service import lock_workflow, cancel_pending
    lock_workflow(conn)
    with conn.cursor() as cur:
        cur.execute("SELECT DISTINCT COALESCE(duplicate_of_task_id,id) AS root_id FROM tasks WHERE cluster_id=%s AND status != 'closed'", (cluster_id,))
        roots = list(cur.fetchall())
        for root in roots:
            cancel_pending(conn, root['root_id'], 'cluster_progress_changed', reopen=True)
        cur.execute(
            "UPDATE clusters SET status = %s WHERE id = %s RETURNING id, status",
            (status, cluster_id),
        )
        cluster = cur.fetchone()
        if not cluster:
            return None

        cur.execute(
            """
            UPDATE tasks
            SET status = %s
            WHERE cluster_id = %s AND status != 'closed'
            RETURNING id, grievance_id
            """,
            (status, cluster_id),
        )
        updated_tasks = list(cur.fetchall())

        if status == "closed":
            grievance_ids = {int(t["grievance_id"]) for t in updated_tasks}
            for gid in grievance_ids:
                cur.execute(
                    """
                    SELECT COUNT(*) AS remaining
                    FROM tasks
                    WHERE grievance_id = %s AND status != 'closed'
                    """,
                    (gid,),
                )
                if int(cur.fetchone()["remaining"]) == 0:
                    cur.execute(
                        "UPDATE grievances SET status = 'closed', updated_at = now() WHERE id = %s",
                        (gid,),
                    )

    audit(
        conn,
        actor=f"officer:{officer.strip()}",
        action="cluster_status_updated",
        entity="cluster",
        entity_id=str(cluster_id),
        detail={"status": status, "updated_tasks": len(updated_tasks)},
    )
    return {
        "cluster_id": cluster_id,
        "status": status,
        "updated_tasks": len(updated_tasks),
    }
