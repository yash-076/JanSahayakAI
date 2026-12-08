"""End-to-end demo test covering Phase 1b, Phase 2 clustering, Phase 3 verification, and Phase 4 root-cause."""

import json
import math
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient

from app.clusters.embed import EMBEDDING_DIM, register_fake_embedder
from app.core.config import settings
from app.core.llm import register_mock
from app.intake.schemas import Category, Extraction, FollowUp, Issue, Urgency
from app.main import app
from app.rootcause.hypothesis import RootCauseHypothesis
from app.verification.vision import VisionResult
from tests.assets.make_photos import generate_demo_photos


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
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


class _FakeE2ECursor:
    """In-memory cursor supporting all Phase 1-4 tables for the E2E demo test."""

    def __init__(self, db: "_FakeE2EDB") -> None:
        self._db = db
        self._one: dict[str, Any] | None = None
        self._many: list[dict[str, Any]] = []

    def __enter__(self) -> "_FakeE2ECursor":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split())
        self._one = None
        self._many = []

        # --- intake_sessions ---
        if q.startswith("INSERT INTO intake_sessions"):
            sid, turns, acc_masked, acc_raw, lat, lng, language, input_mode = params
            row = {
                "id": sid,
                "status": "active",
                "turn_count": 0,
                "turns": list(turns.obj),
                "accumulated_masked": acc_masked,
                "accumulated_raw": acc_raw,
                "lat": lat,
                "lng": lng,
                "language": language,
                "input_mode": input_mode,
                "public_id": None,
                "created_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc),
            }
            self._db.sessions[sid] = row
            self._one = dict(row)
        elif q.startswith("SELECT * FROM intake_sessions WHERE id = %s"):
            row = self._db.sessions.get(params[0])
            self._one = dict(row) if row else None
        elif q.startswith("UPDATE intake_sessions SET lat = %s"):
            lat, lng, resolution, sid = params
            self._db.sessions[sid].update(lat=lat, lng=lng, location_resolution=resolution.obj)
        elif q.startswith("UPDATE grievances SET location_resolution = %s"):
            resolution, gid = params
            next(row for row in self._db.grievances if row["id"] == gid)["location_resolution"] = resolution.obj
        elif q.startswith("UPDATE intake_sessions SET status = 'closed'"):
            public_id, sid = params
            self._db.sessions[sid]["status"] = "closed"
            self._db.sessions[sid]["public_id"] = public_id
        elif q.startswith("UPDATE intake_sessions SET turn_count = %s, turns = %s, updated_at"):
            turn_count, turns, sid = params
            self._db.sessions[sid]["turn_count"] = turn_count
            self._db.sessions[sid]["turns"] = list(turns.obj)
        elif q.startswith("UPDATE intake_sessions SET turns = %s"):
            turns, acc_masked, acc_raw, language, sid = params
            s = self._db.sessions[sid]
            s["turns"] = list(turns.obj)
            s["accumulated_masked"] = acc_masked
            s["accumulated_raw"] = acc_raw
            s["language"] = language

        # --- routing / grievances / tasks ---
        elif q.startswith("SELECT department_code FROM category_map"):
            dept = self._db.category_map.get(params[0])
            self._one = {"department_code": dept} if dept else None
        elif q.startswith("SELECT id FROM wards"):
            self._one = {"id": 2}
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
                g = next((x for x in self._db.grievances if x["id"] == t["grievance_id"]), {})
                self._one = {**t, "ward_id": g.get("ward_id")}
        elif q.startswith("SELECT COUNT(*) AS cnt FROM tasks WHERE cluster_id = %s"):
            cid = params[0]
            self._one = {"cnt": sum(1 for t in self._db.tasks if t["cluster_id"] == cid)}
        elif q.startswith("SELECT 1 FROM root_cause_alerts"):
            self._one = {"ok": 1} if self._db.alerts else None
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

        # --- clusters ---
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
        elif q.startswith("UPDATE tasks SET cluster_id = %s WHERE id = %s"):
            cid, tid = params
            next(x for x in self._db.tasks if x["id"] == tid)["cluster_id"] = cid
        elif q.startswith("UPDATE clusters SET centroid"):
            pass
        elif q.startswith("SELECT id FROM tasks WHERE cluster_id = %s"):
            cid = params[0]
            self._many = [{"id": t["id"]} for t in self._db.tasks if t["cluster_id"] == cid]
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

        # --- rootcause ---
        elif q.startswith("SELECT r.id AS repair_id"):
            window_days, radius_m = params
            matches = []
            for r in self._db.repairs:
                r_lat, r_lng = r["location"]
                r_time = r["repaired_at"]
                for t in self._db.tasks:
                    if t["category"] != r["category"]:
                        continue
                    if not (r_time < t["created_at"] <= r_time + timedelta(days=window_days)):
                        continue
                    g = next(x for x in self._db.grievances if x["id"] == t["grievance_id"])
                    if g.get("location") is None:
                        continue
                    g_lat, g_lng = g["location"]
                    if _haversine_m(r_lat, r_lng, g_lat, g_lng) <= radius_m:
                        matches.append(
                            {
                                "repair_id": r["id"],
                                "asset_ref": r["asset_ref"],
                                "category": r["category"],
                                "location": r["location"],
                                "repaired_at": r_time,
                                "task_id": t["id"],
                                "grievance_id": t["grievance_id"],
                                "urgency": t["urgency"],
                                "summary": t["summary"],
                                "task_status": t["status"],
                                "ward_id": g["ward_id"],
                            }
                        )
            self._many = matches
        elif q.startswith("WITH ward_counts AS"):
            self._many = []
        elif q.startswith("INSERT INTO root_cause_alerts"):
            aid = len(self._db.alerts) + 1
            (
                ward_id,
                category,
                asset_ref,
                score,
                summary,
                hypothesis,
                recommendation,
                caveats,
                confidence,
                location,
                evidence_summary,
            ) = params
            row = {
                "id": aid,
                "ward_id": ward_id,
                "category": category,
                "asset_ref": asset_ref,
                "score": score,
                "summary": summary,
                "hypothesis": hypothesis,
                "recommendation": recommendation,
                "caveats": caveats,
                "confidence": confidence,
                "location": location,
                "evidence_summary": evidence_summary.obj,
                "status": "pending",
                "created_at": datetime.now(timezone.utc),
            }
            self._db.alerts.append(row)
            self._one = dict(row)

        # --- verification ---
        elif q.startswith("SELECT t.id, t.grievance_id, t.category, t.summary, t.urgency"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                g = next((x for x in self._db.grievances if x["id"] == t["grievance_id"]), {})
                loc = g.get("location")
                self._one = {
                    **t,
                    "g_lat": loc[0] if loc else None,
                    "g_lng": loc[1] if loc else None,
                }
        elif q.startswith("INSERT INTO evidence"):
            eid = len(self._db.evidence) + 1
            gid, tid, kind, path, elat, elon, ets = params
            row = {
                "id": eid,
                "grievance_id": gid,
                "task_id": tid,
                "kind": kind,
                "file_path": path,
                "exif_lat": elat,
                "exif_lon": elon,
                "exif_timestamp": ets,
                "created_at": datetime.now(timezone.utc),
            }
            self._db.evidence.append(row)
            self._one = dict(row)
        elif q.startswith("SELECT file_path FROM evidence WHERE task_id = %s AND kind = 'before'"):
            rows = [
                e for e in self._db.evidence if e["task_id"] == params[0] and e["kind"] == "before"
            ]
            self._one = {"file_path": rows[-1]["file_path"]} if rows else None
        elif q.startswith("SELECT citizen_resolved FROM verifications"):
            rows = [
                v
                for v in self._db.verifications
                if v["task_id"] == params[0] and v["citizen_resolved"] is not None
            ]
            self._one = {"citizen_resolved": rows[-1]["citizen_resolved"]} if rows else None
        elif q.startswith("INSERT INTO verifications"):
            vid = len(self._db.verifications) + 1
            tid, status, outcome, signals, reasons, cit, _flags, notes = params
            row = {
                "id": vid,
                "task_id": tid,
                "status": status,
                "outcome": outcome,
                "signals": signals.obj,
                "reasons": reasons.obj,
                "citizen_resolved": cit,
                "notes": notes,
                "created_at": datetime.now(timezone.utc),
            }
            self._db.verifications.append(row)
            self._one = dict(row)
        elif q.startswith("UPDATE tasks SET status = 'closed', needs_review = FALSE"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                t["status"] = "closed"
                t["needs_review"] = False
        elif q.startswith("SELECT COUNT(*) AS remaining FROM tasks"):
            gid = params[0]
            rem = sum(
                1 for t in self._db.tasks if t["grievance_id"] == gid and t["status"] != "closed"
            )
            self._one = {"remaining": rem}
        elif q.startswith("UPDATE grievances SET status = 'closed'"):
            g = next((x for x in self._db.grievances if x["id"] == params[0]), None)
            if g:
                g["status"] = "closed"
        elif q.startswith("UPDATE tasks SET needs_review = TRUE"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                t["needs_review"] = True
        elif q.startswith("SELECT id, grievance_id, urgency"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            self._one = dict(t) if t else None
        elif q.startswith("SELECT signals FROM verifications"):
            rows = [v for v in self._db.verifications if v["task_id"] == params[0]]
            self._one = {"signals": rows[-1]["signals"]} if rows else None

        # --- audit_log ---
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

    def fetchone(self) -> dict[str, Any] | None:
        return self._one

    def fetchall(self) -> list[dict[str, Any]]:
        return self._many


class _FakeE2EConn:
    def __init__(self, db: "_FakeE2EDB") -> None:
        self._db = db

    def cursor(self) -> _FakeE2ECursor:
        return _FakeE2ECursor(self._db)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


class _FakeE2EDB:
    """Pre-seeded in-memory DB with 15-task water cluster and 3-repair Road-GT-Rd-07."""

    def __init__(self) -> None:
        self.seq = 1149
        self.category_map = {
            "pothole": "PWD",
            "drain_blockage": "MC",
            "streetlight": "ELEC",
            "water_supply": "WATER",
        }
        self.sessions: dict[str, dict[str, Any]] = {}
        self.grievances: list[dict[str, Any]] = []
        self.tasks: list[dict[str, Any]] = []
        self.clusters: list[dict[str, Any]] = [
            {
                "id": 1,
                "title": "No water supply in Kakadeo",
                "category": "water_supply",
                "department_code": "WATER",
                "status": "open",
                "centroid": {"lat": 26.452, "lng": 80.292},
                "created_at": datetime.now(timezone.utc),
            }
        ]
        self.repairs: list[dict[str, Any]] = []
        self.alerts: list[dict[str, Any]] = []
        self.evidence: list[dict[str, Any]] = []
        self.verifications: list[dict[str, Any]] = []
        self.audit_log: list[dict[str, Any]] = []

        now = datetime.now(timezone.utc)
        water_vec = [1.0] + [0.0] * (EMBEDDING_DIM - 1)
        for i in range(15):
            gid = len(self.grievances) + 1
            self.grievances.append(
                {
                    "id": gid,
                    "public_id": f"JS-{1000 + i}",
                    "ward_id": 2,
                    "location": (26.452 + i * 0.0001, 80.292),
                    "status": "open",
                    "created_at": now - timedelta(days=2),
                }
            )
            self.tasks.append(
                {
                    "id": len(self.tasks) + 1,
                    "grievance_id": gid,
                    "suffix": "A",
                    "category": "water_supply",
                    "department_code": "WATER",
                    "urgency": "high",
                    "summary": "No municipal water supply in Kakadeo",
                    "status": "open",
                    "needs_review": False,
                    "cluster_id": 1,
                    "embedding": water_vec,
                    "priority_score": 9.0,
                    "priority_breakdown": {},
                    "sla_due_at": now + timedelta(hours=48),
                    "escalation_level": 0,
                    "created_at": now - timedelta(days=2),
                }
            )

        for idx, days_ago in enumerate([160, 110, 55], start=1):
            r_time = now - timedelta(days=days_ago)
            self.repairs.append(
                {
                    "id": idx,
                    "asset_ref": "Road-GT-Rd-07",
                    "category": "pothole",
                    "location": (26.442, 80.345),
                    "repaired_at": r_time,
                }
            )
            gid = len(self.grievances) + 1
            self.grievances.append(
                {
                    "id": gid,
                    "public_id": f"JS-{1100 + idx}",
                    "ward_id": 3,
                    "location": (26.4421, 80.3451),
                    "status": "open",
                    "created_at": r_time + timedelta(days=10),
                }
            )
            self.tasks.append(
                {
                    "id": len(self.tasks) + 1,
                    "grievance_id": gid,
                    "suffix": "A",
                    "category": "pothole",
                    "department_code": "PWD",
                    "urgency": "high",
                    "summary": f"Pothole returned on GT Road #{idx}",
                    "status": "open",
                    "needs_review": False,
                    "cluster_id": None,
                    "embedding": None,
                    "priority_score": 4.0,
                    "priority_breakdown": {},
                    "sla_due_at": now + timedelta(hours=48),
                    "escalation_level": 0,
                    "created_at": r_time + timedelta(days=10),
                }
            )

    @contextmanager
    def connect(self):
        yield _FakeE2EConn(self)


def test_full_demo_e2e(monkeypatch, tmp_path) -> None:
    """Full demo: conversational intake -> 16th cluster join -> root-cause -> bad/good verification -> audit."""
    db = _FakeE2EDB()
    monkeypatch.setattr("app.intake.router.get_conn", db.connect)
    monkeypatch.setattr("app.clusters.router.get_conn", db.connect)
    monkeypatch.setattr("app.rootcause.router.get_conn", db.connect)
    monkeypatch.setattr("app.verification.router.get_conn", db.connect)
    monkeypatch.setattr(settings, "llm_provider", "mock")
    monkeypatch.setattr(settings, "embeddings_mode", "fake")
    monkeypatch.setattr(settings, "uploads_dir", str(tmp_path / "uploads"))
    monkeypatch.setenv("EMBEDDINGS", "fake")

    register_fake_embedder(
        lambda t: ([1.0] + [0.0] * (EMBEDDING_DIM - 1))
        if t.startswith("water_supply")
        else ([0.0, 1.0] + [0.0] * (EMBEDDING_DIM - 2))
    )

    register_mock(
        FollowUp,
        lambda p: FollowUp(
            complete=True, missing_fields=[], next_question=None, language="hi"
        )
        if "काकादेव" in str(p)
        else FollowUp(
            complete=False,
            missing_fields=["location"],
            next_question="यह समस्या किस इलाके में है?",
            language="hi",
        ),
    )

    def _mock_extract(p: Any) -> Extraction:
        txt = (p.to_string() if hasattr(p, "to_string") else str(p)).lower()
        if "पानी नहीं" in txt:
            return Extraction(
                issues=[
                    Issue(
                        category=Category.water_supply,
                        sub_type="no_water",
                        urgency=Urgency.high,
                        summary="No municipal water supply in Kakadeo",
                        confidence=0.92,
                    )
                ],
                location_text="Kakadeo Ward 2",
                language="hi",
                overall_confidence=0.92,
            )
        return Extraction(
            issues=[
                Issue(
                    category=Category.pothole,
                    sub_type="deep_pothole",
                    urgency=Urgency.high,
                    summary="Deep pothole on main road",
                    confidence=0.91,
                ),
                Issue(
                    category=Category.streetlight,
                    sub_type="lamp_outage",
                    urgency=Urgency.normal,
                    summary="Streetlight out",
                    confidence=0.88,
                ),
            ],
            location_text="Kakadeo",
            language="hi",
            overall_confidence=0.90,
        )

    register_mock(Extraction, _mock_extract)
    register_mock(
        RootCauseHypothesis,
        lambda _p: RootCauseHypothesis(
            probable_cause="Sub-base drainage failure under GT Road segment 07",
            recommendation="Permanent drainage and sub-base engineering review",
            confidence=0.84,
            caveats="Confirm with core sample test.",
        ),
    )
    register_mock(
        VisionResult,
        lambda _m: VisionResult(
            issue_resolved=True,
            matches_complaint=True,
            same_scene_plausible=True,
            confidence=0.93,
            notes="Road patch visible and clear.",
        ),
    )

    client = TestClient(app)

    # Step 1: Vague Hindi complaint -> follow-up -> answer -> routed tasks
    r_start = client.post(
        "/intake/start",
        json={"text": "सड़क पर गड्ढा है और लाइट बंद है, 2 दिन से दिक्कत है"},
    )
    assert r_start.status_code == 200
    assert r_start.json()["done"] is False
    sid = r_start.json()["session_id"]

    r_reply = client.post(
        f"/intake/{sid}/reply",
        json={"text": "काकादेव मेन रोड के पास, मेरा फोन 9876543210", "lat": 26.4525, "lng": 80.2921},
    )
    assert r_reply.status_code == 200
    assert r_reply.json()["done"] is True
    assert [(t["suffix"], t["department"]) for t in r_reply.json()["tasks"]] == [
        ("A", "PWD"),
        ("B", "ELEC"),
    ]

    # Step 2: 16th water complaint joins existing cluster 1
    r_water = client.post(
        "/grievance",
        json={
            "text": "काकादेव में पानी नहीं आ रहा है",
            "lat": 26.4525,
            "lng": 80.2921,
        },
    )
    assert r_water.status_code == 200
    cluster_detail = client.get("/clusters/1").json()
    assert cluster_detail["size"] == 16

    # Step 3: Root-cause detection flags Road-GT-Rd-07
    rc_resp = client.post("/rootcause/run").json()
    assert rc_resp["alerts_upserted"] == 1
    assert rc_resp["alerts"][0]["asset_ref"] == "Road-GT-Rd-07"

    # Step 4: Bad then good evidence on a task (task 18, GT Road pothole at 26.4421, 80.3451)
    photos = generate_demo_photos(
        out_dir=tmp_path / "photos",
        lat=26.4421,
        lng=80.3451,
    )
    target_task_id = 18
    r_bad = client.post(
        f"/tasks/{target_task_id}/evidence",
        data={"kind": "after"},
        files={"file": ("bad.jpg", photos["after_wrong_location"].read_bytes(), "image/jpeg")},
    )
    assert r_bad.status_code == 200
    assert r_bad.json()["outcome"] == "review"

    r_good = client.post(
        f"/tasks/{target_task_id}/evidence",
        data={"kind": "after"},
        files={"file": ("good.jpg", photos["after_good"].read_bytes(), "image/jpeg")},
    )
    assert r_good.status_code == 200
    assert r_good.json()["outcome"] == "review"  # awaiting citizen confirmation

    r_cit = client.post(
        f"/tasks/{target_task_id}/citizen-confirm",
        json={"resolved": True},
    )
    assert r_cit.status_code == 200
    assert r_cit.json()["outcome"] == "review"  # explicit officer resolution is still required

    # Step 5: Audit trail has entries for every step
    actions = {a["action"] for a in db.audit_log}
    for expected in (
        "intake_message",
        "followup_question",
        "followup_reply",
        "pii_masked",
        "extracted",
        "routed",
        "clustered",
        "rootcause_detected",
        "evidence_uploaded",
        "verification_evaluated",
    ):
        assert expected in actions

    register_fake_embedder(None)
