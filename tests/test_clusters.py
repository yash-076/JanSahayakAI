"""Tests for Phase 2: geo-semantic duplicate detection, clustering, and status propagation."""

import json
import math
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi.testclient import TestClient

from app.clusters.embed import EMBEDDING_DIM, register_fake_embedder
from app.core.config import settings
from app.core.llm import register_mock
from app.intake.schemas import Category, Extraction, Issue, Urgency
from app.main import app


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute distance in meters between two WGS84 coordinates."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _cosine_distance(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return 1.0 - (dot / (na * nb))


class _FakeClusterCursor:
    """In-memory cursor supporting PostGIS ST_DWithin and pgvector cosine distance."""

    def __init__(self, db: "_FakeClusterDB") -> None:
        self._db = db
        self._one: dict[str, Any] | None = None
        self._many: list[dict[str, Any]] = []

    def __enter__(self) -> "_FakeClusterCursor":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split())
        self._one = None
        self._many = []

        if q.startswith("SELECT department_code FROM category_map"):
            dept = self._db.category_map.get(params[0])
            self._one = {"department_code": dept} if dept else None
        elif q.startswith("SELECT id FROM wards"):
            self._one = None
        elif q.startswith("SELECT nextval('grievance_public_seq')"):
            self._db.seq += 1
            self._one = {"seq": self._db.seq}
        elif q.startswith("INSERT INTO grievances"):
            gid = len(self._db.grievances) + 1
            if "ST_SetSRID" in q:
                (
                    public_id,
                    raw_text,
                    masked_text,
                    lng,
                    lat,
                    location_text,
                    ward_id,
                    channel,
                    language,
                    pii_findings,
                    overall_confidence,
                    needs_review,
                    review_reason,
                ) = params
                loc = (lat, lng)
            else:
                (
                    public_id,
                    raw_text,
                    masked_text,
                    location_text,
                    ward_id,
                    channel,
                    language,
                    pii_findings,
                    overall_confidence,
                    needs_review,
                    review_reason,
                ) = params
                loc = None
            row = {
                "id": gid,
                "public_id": public_id,
                "raw_text": raw_text,
                "masked_text": masked_text,
                "location": loc,
                "location_text": location_text,
                "ward_id": ward_id,
                "status": "open",
                "needs_review": needs_review,
                "review_reason": review_reason,
                "created_at": datetime.now(timezone.utc),
            }
            self._db.grievances.append(row)
            self._one = {"id": gid}
        elif q.startswith("INSERT INTO tasks"):
            tid = len(self._db.tasks) + 1
            (
                grievance_id,
                suffix,
                title,
                description,
                category,
                sub_type,
                summary,
                department_code,
                urgency,
                confidence,
                needs_review,
            ) = params
            row = {
                "id": tid,
                "grievance_id": grievance_id,
                "suffix": suffix,
                "title": title,
                "description": description,
                "category": category,
                "sub_type": sub_type,
                "summary": summary,
                "department_code": department_code,
                "urgency": urgency,
                "confidence": confidence,
                "needs_review": needs_review,
                "cluster_id": None,
                "embedding": None,
                "status": "open",
                "priority_score": 0.0,
                "priority_breakdown": {},
                "sla_due_at": None,
                "escalation_level": 0,
                "created_at": datetime.now(timezone.utc),
            }
            self._db.tasks.append(row)
            self._one = {
                "id": tid,
                "suffix": suffix,
                "category": category,
                "department_code": department_code,
                "urgency": urgency,
            }
        elif q.startswith("SELECT t.id, t.urgency, t.category, t.cluster_id"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                self._one = {**t, "ward_id": None}
        elif q.startswith("SELECT COUNT(*) AS cnt FROM tasks WHERE cluster_id = %s"):
            cid = params[0]
            self._one = {"cnt": sum(1 for t in self._db.tasks if t["cluster_id"] == cid)}
        elif q.startswith("SELECT 1 FROM root_cause_alerts"):
            self._one = None
        elif q.startswith("UPDATE tasks SET priority_score"):
            score, breakdown, sla, tid = params
            t = next((x for x in self._db.tasks if x["id"] == tid), None)
            if t:
                t["priority_score"] = score
                t["priority_breakdown"] = breakdown.obj
                if t["sla_due_at"] is None:
                    t["sla_due_at"] = sla
                self._one = {
                    "id": tid,
                    "priority_score": t["priority_score"],
                    "priority_breakdown": t["priority_breakdown"],
                    "sla_due_at": t["sla_due_at"],
                    "escalation_level": t["escalation_level"],
                }
        elif q.startswith("SELECT t.id, t.category, t.summary, t.department_code"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                g = next((x for x in self._db.grievances if x["id"] == t["grievance_id"]), {})
                self._one = {
                    **t,
                    "has_embedding": t["embedding"] is not None,
                    "embedding_text": json.dumps(t["embedding"]) if t["embedding"] else None,
                    "ward_id": g.get("ward_id"),
                    "location": g.get("location"),
                }
        elif q.startswith("UPDATE tasks SET embedding = %s::vector WHERE id = %s"):
            vec_str, tid = params
            t = next((x for x in self._db.tasks if x["id"] == tid), None)
            if t:
                t["embedding"] = json.loads(vec_str)
        elif "FROM tasks t2 JOIN grievances g2" in q:
            vec_str, tid, cat, _created_at, _win, loc, radius_m, _v2, max_dist, _v3 = params
            vec = json.loads(vec_str)
            lat1, lng1 = loc
            matches = []
            for t2 in self._db.tasks:
                if t2["id"] == tid or t2["category"] != cat or t2["embedding"] is None:
                    continue
                g2 = next((x for x in self._db.grievances if x["id"] == t2["grievance_id"]), {})
                if g2.get("location") is None:
                    continue
                lat2, lng2 = g2["location"]
                if _haversine_m(lat1, lng1, lat2, lng2) > radius_m:
                    continue
                dist = _cosine_distance(vec, t2["embedding"])
                if dist < max_dist:
                    matches.append({"id": t2["id"], "cluster_id": t2["cluster_id"], "distance": dist})
            self._many = sorted(matches, key=lambda m: m["distance"])
        elif q.startswith("INSERT INTO clusters"):
            cid = len(self._db.clusters) + 1
            title, category, dept, ward_id = params
            self._db.clusters.append(
                {
                    "id": cid,
                    "title": title,
                    "category": category,
                    "department_code": dept,
                    "ward_id": ward_id,
                    "centroid": None,
                    "status": "open",
                    "created_at": datetime.now(timezone.utc),
                }
            )
            self._one = {"id": cid}
        elif q.startswith("UPDATE tasks SET cluster_id = %s WHERE id = ANY(%s)"):
            cid, tids = params
            for t in self._db.tasks:
                if t["id"] in tids:
                    t["cluster_id"] = cid
        elif q.startswith("UPDATE tasks SET cluster_id = %s WHERE id = %s"):
            cid, tid = params
            t = next((x for x in self._db.tasks if x["id"] == tid), None)
            if t:
                t["cluster_id"] = cid
        elif q.startswith("UPDATE clusters SET centroid"):
            cid = params[0]
            pts = [
                next(x for x in self._db.grievances if x["id"] == t["grievance_id"])["location"]
                for t in self._db.tasks
                if t["cluster_id"] == cid
            ]
            pts = [p for p in pts if p is not None]
            if pts:
                avg_lat = sum(p[0] for p in pts) / len(pts)
                avg_lng = sum(p[1] for p in pts) / len(pts)
                c = next(x for x in self._db.clusters if x["id"] == cid)
                c["centroid"] = {"lat": avg_lat, "lng": avg_lng}
        elif q.startswith("SELECT id FROM tasks WHERE cluster_id = %s"):
            cid = params[0]
            self._many = [{"id": t["id"]} for t in self._db.tasks if t["cluster_id"] == cid]
        elif q.startswith("INSERT INTO audit_log"):
            actor, action, entity, entity_id, detail = params
            self._db.audit_log.append(
                {
                    "actor": actor,
                    "action": action,
                    "entity": entity,
                    "entity_id": entity_id,
                    "detail": detail.obj,
                }
            )
        elif "FROM clusters c LEFT JOIN tasks t" in q:
            rows = []
            for c in self._db.clusters:
                linked = [t for t in self._db.tasks if t["cluster_id"] == c["id"]]
                rows.append(
                    {
                        "id": c["id"],
                        "category": c["category"],
                        "department_code": c["department_code"],
                        "status": c["status"],
                        "size": len(linked),
                        "centroid": c["centroid"],
                        "sample_summaries": [t["summary"] for t in linked[:3]],
                    }
                )
            self._many = sorted(rows, key=lambda r: r["size"], reverse=True)
        elif "FROM clusters c WHERE c.id = %s" in q:
            c = next((x for x in self._db.clusters if x["id"] == params[0]), None)
            self._one = dict(c) if c else None
        elif "FROM tasks t JOIN grievances g ON g.id = t.grievance_id WHERE t.cluster_id = %s" in q:
            cid = params[0]
            self._many = [
                {
                    "public_id": next(x for x in self._db.grievances if x["id"] == t["grievance_id"])["public_id"],
                    "task_id": t["id"],
                    "suffix": t["suffix"],
                    "status": t["status"],
                    "category": t["category"],
                    "department_code": t["department_code"],
                    "urgency": t["urgency"],
                    "summary": t["summary"],
                    "priority_score": t["priority_score"],
                }
                for t in self._db.tasks
                if t["cluster_id"] == cid
            ]
        elif q.startswith("UPDATE clusters SET status = %s WHERE id = %s"):
            status, cid = params
            c = next((x for x in self._db.clusters if x["id"] == cid), None)
            if c:
                c["status"] = status
                self._one = {"id": cid, "status": status}
        elif q.startswith("UPDATE tasks SET status = %s WHERE cluster_id = %s"):
            status, cid = params
            updated = []
            for t in self._db.tasks:
                if t["cluster_id"] == cid:
                    t["status"] = status
                    updated.append({"id": t["id"], "grievance_id": t["grievance_id"]})
            self._many = updated

    def fetchone(self) -> dict[str, Any] | None:
        return self._one

    def fetchall(self) -> list[dict[str, Any]]:
        return self._many


class _FakeClusterConn:
    def __init__(self, db: "_FakeClusterDB") -> None:
        self._db = db

    def cursor(self) -> _FakeClusterCursor:
        return _FakeClusterCursor(self._db)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


class _FakeClusterDB:
    def __init__(self) -> None:
        self.seq = 999
        self.category_map = {"water_supply": "WATER", "pothole": "PWD"}
        self.grievances: list[dict[str, Any]] = []
        self.tasks: list[dict[str, Any]] = []
        self.clusters: list[dict[str, Any]] = []
        self.audit_log: list[dict[str, Any]] = []

    @contextmanager
    def connect(self):
        yield _FakeClusterConn(self)


def test_15_water_complaints_cluster_while_far_and_different_category_stay_separate(
    monkeypatch,
) -> None:
    """15 water complaints within 300m form 1 cluster; 5km away and different-category stay unclustered."""
    db = _FakeClusterDB()
    monkeypatch.setattr("app.intake.router.get_conn", db.connect)
    monkeypatch.setattr("app.clusters.router.get_conn", db.connect)
    monkeypatch.setattr(settings, "llm_provider", "mock")
    monkeypatch.setattr(settings, "embeddings_mode", "fake")
    monkeypatch.setenv("EMBEDDINGS", "fake")

    # Controlled 384-dim vectors: water_supply -> [1, 0, ...], pothole -> [0, 1, ...]
    def _controlled_embed(text: str) -> list[float]:
        vec = [0.0] * EMBEDDING_DIM
        if text.startswith("water_supply"):
            vec[0] = 1.0
        else:
            vec[1] = 1.0
        return vec

    register_fake_embedder(_controlled_embed)

    def _mock_extract(prompt_val: Any) -> Extraction:
        txt = prompt_val.to_string() if hasattr(prompt_val, "to_string") else str(prompt_val)
        if "big pothole" in txt.lower():
            return Extraction(
                issues=[
                    Issue(
                        category=Category.pothole,
                        sub_type="road_pothole",
                        urgency=Urgency.high,
                        summary="Big pothole on road",
                        confidence=0.9,
                    )
                ],
                location_text="Sector 5",
                language="en",
                overall_confidence=0.9,
            )
        return Extraction(
            issues=[
                Issue(
                    category=Category.water_supply,
                    sub_type="no_water",
                    urgency=Urgency.high,
                    summary="No water supply since morning",
                    confidence=0.9,
                )
            ],
            location_text="Sector 5",
            language="en",
            overall_confidence=0.9,
        )

    register_mock(Extraction, _mock_extract)
    client = TestClient(app)

    base_lat, base_lng = 26.8467, 80.9462  # Lucknow

    # 15 water complaints within ~280m of each other (0.00018 deg ~ 20m per step)
    public_ids = []
    for i in range(15):
        resp = client.post(
            "/grievance",
            json={
                "text": f"No water supply in block {i}",
                "lat": base_lat + (i * 0.00015),
                "lng": base_lng,
            },
        )
        assert resp.status_code == 200
        public_ids.append(resp.json()["public_id"])

    assert len(set(public_ids)) == 15

    # 1 similar water complaint ~5 km away (0.045 deg lat ~ 5 km)
    far_resp = client.post(
        "/grievance",
        json={
            "text": "No water supply far away",
            "lat": base_lat + 0.045,
            "lng": base_lng,
        },
    )
    assert far_resp.status_code == 200

    # 1 different category (pothole) within 50 m
    diff_resp = client.post(
        "/grievance",
        json={
            "text": "Big pothole near Sector 5",
            "lat": base_lat + 0.0002,
            "lng": base_lng,
        },
    )
    assert diff_resp.status_code == 200

    # Verify exactly 1 cluster of size 15
    clusters = client.get("/clusters").json()
    assert len(clusters) == 1
    assert clusters[0]["size"] == 15
    assert clusters[0]["category"] == "water_supply"
    cid = clusters[0]["id"]

    detail = client.get(f"/clusters/{cid}").json()
    assert detail["size"] == 15
    assert len({t["public_id"] for t in detail["tasks"]}) == 15

    # Priority of clustered tasks reflects cluster_bonus (15 tasks -> capped at 10 * 0.5 = 5.0)
    assert detail["tasks"][0]["priority_score"] >= 9.0  # 4.0 high + 5.0 cluster_bonus

    # Far and different-category tasks remain unclustered
    far_task = next(t for t in db.tasks if t["id"] == far_resp.json()["tasks"][0]["id"])
    diff_task = next(t for t in db.tasks if t["id"] == diff_resp.json()["tasks"][0]["id"])
    assert far_task["cluster_id"] is None
    assert diff_task["cluster_id"] is None

    # Status propagation updates all 15 tasks and logs 1 audit entry
    status_resp = client.post(
        f"/clusters/{cid}/status",
        json={"status": "in_progress", "officer": "water_head"},
    )
    assert status_resp.status_code == 200
    assert status_resp.json()["updated_tasks"] == 15
    assert all(t["status"] == "in_progress" for t in db.tasks if t["cluster_id"] == cid)
    assert sum(1 for a in db.audit_log if a["action"] == "cluster_status_updated") == 1

    register_fake_embedder(None)
