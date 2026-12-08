"""FastAPI routes for geo-semantic duplicate clusters."""

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.clusters.service import get_cluster, list_clusters, update_cluster_status
from app.core.db import get_conn

router = APIRouter()


class ClusterStatusRequest(BaseModel):
    """Request payload for updating a cluster's work-order status."""

    status: Literal["open", "scheduled", "in_progress", "closed"]
    officer: str = Field(min_length=1)


@router.get("/clusters")
def get_clusters() -> list[dict[str, Any]]:
    """List duplicate clusters with size, centroid, and sample summaries."""
    with get_conn() as conn:
        return list_clusters(conn)


@router.get("/clusters/{cluster_id}")
def read_cluster(cluster_id: int) -> dict[str, Any]:
    """Get a cluster and all linked complaints with individual public_ids."""
    with get_conn() as conn:
        cluster = get_cluster(conn, cluster_id)
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    return cluster


@router.post("/clusters/{cluster_id}/status")
def set_cluster_status(
    cluster_id: int, payload: ClusterStatusRequest
) -> dict[str, Any]:
    """Update cluster status and propagate it to every linked task."""
    with get_conn() as conn:
        try:
            result = update_cluster_status(
                conn, cluster_id=cluster_id, status=payload.status, officer=payload.officer,
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    if not result:
        raise HTTPException(status_code=404, detail="Cluster not found")
    return result
