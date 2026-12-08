"""Tests for Phase 3: EXIF metadata, vision AI, citizen confirmation, and adaptive verification."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from io import BytesIO
from typing import Any

from fastapi.testclient import TestClient
from PIL import ExifTags, Image

from app.core.config import settings
from app.core.llm import register_mock
from app.main import app
from app.verification.vision import VisionResult


def _to_dms(deg_float: float) -> tuple[Fraction, Fraction, Fraction]:
    d = int(abs(deg_float))
    rem = (abs(deg_float) - d) * 60.0
    m = int(rem)
    s = int(round((rem - m) * 60.0 * 100))
    return (Fraction(d, 1), Fraction(m, 1), Fraction(s, 100))


def _make_jpeg(
    *,
    lat: float | None = None,
    lng: float | None = None,
    taken_at: datetime | None = None,
    color: tuple[int, int, int] = (120, 180, 90),
) -> bytes:
    """Generate a small JPEG image with optional EXIF GPS and DateTimeOriginal."""
    img = Image.new("RGB", (32, 32), color=color)
    exif = Image.Exif()
    if lat is not None and lng is not None:
        gps_ifd = {
            1: "N" if lat >= 0 else "S",
            2: _to_dms(lat),
            3: "E" if lng >= 0 else "W",
            4: _to_dms(lng),
        }
        exif[ExifTags.IFD.GPSInfo] = gps_ifd
    if taken_at is not None:
        exif[ExifTags.IFD.Exif] = {
            36867: taken_at.astimezone(timezone.utc).strftime("%Y:%m:%d %H:%M:%S")
        }
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


class _FakeVerifyCursor:
    """In-memory cursor for verification, evidence, tasks, and grievances."""

    def __init__(self, db: "_FakeVerifyDB") -> None:
        self._db = db
        self._one: dict[str, Any] | None = None
        self._many: list[dict[str, Any]] = []

    def __enter__(self) -> "_FakeVerifyCursor":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split())
        self._one = None
        self._many = []

        if q.startswith("SELECT t.id, t.grievance_id, t.category, t.summary, t.urgency"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                g = next((x for x in self._db.grievances if x["id"] == t["grievance_id"]), {})
                self._one = {
                    **t,
                    "g_lat": g.get("lat"),
                    "g_lng": g.get("lng"),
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
        elif q.startswith("UPDATE tasks SET status = 'reopened'"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                t["status"] = "reopened"
                t["needs_review"] = True
                t["escalation_level"] = max(t["escalation_level"], 1)
        elif q.startswith("UPDATE tasks SET needs_review = TRUE"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            if t:
                t["needs_review"] = True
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
        elif q.startswith("SELECT id, grievance_id, urgency"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            self._one = dict(t) if t else None
        elif q.startswith("SELECT signals FROM verifications"):
            rows = [v for v in self._db.verifications if v["task_id"] == params[0]]
            self._one = {"signals": rows[-1]["signals"]} if rows else None
        elif q.startswith("SELECT id, status FROM tasks WHERE id = %s"):
            t = next((x for x in self._db.tasks if x["id"] == params[0]), None)
            self._one = {"id": t["id"], "status": t["status"]} if t else None
        elif q.startswith("SELECT id, outcome, signals, reasons"):
            rows = [v for v in self._db.verifications if v["task_id"] == params[0]]
            self._one = dict(rows[-1]) if rows else None
        elif q.startswith("SELECT id, kind, file_path"):
            self._many = [dict(e) for e in self._db.evidence if e["task_id"] == params[0]]

    def fetchone(self) -> dict[str, Any] | None:
        return self._one

    def fetchall(self) -> list[dict[str, Any]]:
        return self._many


class _FakeVerifyConn:
    def __init__(self, db: "_FakeVerifyDB") -> None:
        self._db = db

    def cursor(self) -> _FakeVerifyCursor:
        return _FakeVerifyCursor(self._db)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


class _FakeVerifyDB:
    def __init__(self, *, lat: float = 26.8467, lng: float = 80.9462) -> None:
        self.grievances: list[dict[str, Any]] = [
            {"id": 1, "public_id": "JS-1000", "lat": lat, "lng": lng, "status": "open"}
        ]
        t0 = datetime.now(timezone.utc) - timedelta(hours=2)
        self.tasks: list[dict[str, Any]] = [
            {
                "id": 1,
                "grievance_id": 1,
                "category": "pothole",
                "summary": "Deep pothole repaired",
                "urgency": "high",
                "status": "open",
                "needs_review": False,
                "escalation_level": 0,
                "created_at": t0,
            }
        ]
        self.evidence: list[dict[str, Any]] = []
        self.verifications: list[dict[str, Any]] = []
        self.audit_log: list[dict[str, Any]] = []

    @contextmanager
    def connect(self):
        yield _FakeVerifyConn(self)


def _setup_vision_mock(monkeypatch) -> None:
    monkeypatch.setattr(settings, "llm_provider", "mock")
    register_mock(
        VisionResult,
        lambda _msgs: VisionResult(
            issue_resolved=True,
            matches_complaint=True,
            same_scene_plausible=True,
            confidence=0.92,
            notes="Road surface appears patched and clear.",
        ),
    )


def test_four_photo_pairs_and_citizen_reopen(monkeypatch, tmp_path) -> None:
    """Test good, wrong location, wrong timestamp, no EXIF, and citizen 'no' -> reopen."""
    _setup_vision_mock(monkeypatch)
    monkeypatch.setattr(settings, "uploads_dir", str(tmp_path))

    lat, lng = 26.8467, 80.9462
    now = datetime.now(timezone.utc)
    before_bytes = _make_jpeg(lat=lat, lng=lng, taken_at=now - timedelta(hours=3))

    # 1) Good pair (right place, in window) + citizen confirm yes -> approve
    db1 = _FakeVerifyDB(lat=lat, lng=lng)
    monkeypatch.setattr("app.verification.router.get_conn", db1.connect)
    client = TestClient(app)

    assert (
        client.post(
            "/tasks/1/evidence",
            data={"kind": "before"},
            files={"file": ("before.jpg", before_bytes, "image/jpeg")},
        ).status_code
        == 200
    )
    good_after = _make_jpeg(lat=lat + 0.0001, lng=lng, taken_at=now - timedelta(minutes=10))
    r_after1 = client.post(
        "/tasks/1/evidence",
        data={"kind": "after"},
        files={"file": ("after.jpg", good_after, "image/jpeg")},
    )
    assert r_after1.status_code == 200
    # Before citizen confirms, outcome is review (awaiting citizen confirmation)
    assert r_after1.json()["outcome"] == "review"

    r_cit1 = client.post("/tasks/1/citizen-confirm", json={"resolved": True})
    assert r_cit1.status_code == 200
    assert r_cit1.json()["outcome"] == "review"
    assert db1.tasks[0]["status"] == "open"
    assert db1.grievances[0]["status"] == "open"

    # 2) Wrong location (>100m away) -> review even when citizen confirms yes
    db2 = _FakeVerifyDB(lat=lat, lng=lng)
    monkeypatch.setattr("app.verification.router.get_conn", db2.connect)
    wrong_loc = _make_jpeg(lat=lat + 0.01, lng=lng, taken_at=now - timedelta(minutes=10))
    client.post("/tasks/1/citizen-confirm", json={"resolved": True})
    r_loc = client.post(
        "/tasks/1/evidence",
        data={"kind": "after"},
        files={"file": ("after.jpg", wrong_loc, "image/jpeg")},
    )
    assert r_loc.json()["outcome"] == "review"
    assert any("inconsistent" in r.lower() for r in r_loc.json()["reasons"])

    # 3) Wrong timestamp (before task creation) -> review
    db3 = _FakeVerifyDB(lat=lat, lng=lng)
    monkeypatch.setattr("app.verification.router.get_conn", db3.connect)
    wrong_time = _make_jpeg(lat=lat, lng=lng, taken_at=now - timedelta(days=5))
    client.post("/tasks/1/citizen-confirm", json={"resolved": True})
    r_time = client.post(
        "/tasks/1/evidence",
        data={"kind": "after"},
        files={"file": ("after.jpg", wrong_time, "image/jpeg")},
    )
    assert r_time.json()["outcome"] == "review"
    assert any("timestamp" in r.lower() for r in r_time.json()["reasons"])

    # 4) No EXIF on high-urgency task -> review (inconclusive metadata)
    db4 = _FakeVerifyDB(lat=lat, lng=lng)
    monkeypatch.setattr("app.verification.router.get_conn", db4.connect)
    no_exif = _make_jpeg()
    client.post("/tasks/1/citizen-confirm", json={"resolved": True})
    r_noexif = client.post(
        "/tasks/1/evidence",
        data={"kind": "after"},
        files={"file": ("after.jpg", no_exif, "image/jpeg")},
    )
    assert r_noexif.json()["outcome"] == "review"
    assert any("inconclusive" in r.lower() for r in r_noexif.json()["reasons"])

    # 5) Citizen says "no" -> reopen even when photos look fine
    db5 = _FakeVerifyDB(lat=lat, lng=lng)
    monkeypatch.setattr("app.verification.router.get_conn", db5.connect)
    client.post(
        "/tasks/1/evidence",
        data={"kind": "after"},
        files={"file": ("after.jpg", good_after, "image/jpeg")},
    )
    r_no = client.post("/tasks/1/citizen-confirm", json={"resolved": False})
    assert r_no.status_code == 200
    assert r_no.json()["outcome"] == "reopen"
    assert db5.tasks[0]["status"] == "reopened"
    assert db5.tasks[0]["escalation_level"] >= 1

    # GET /tasks/{id}/verification returns latest state and evidence
    ver_resp = client.get("/tasks/1/verification")
    assert ver_resp.status_code == 200
    assert ver_resp.json()["verification"]["outcome"] == "reopen"


def test_photo_and_citizen_cannot_close_parent_without_officer_approval(monkeypatch, tmp_path) -> None:
    """Photo evidence and citizen agreement cannot substitute for officer approval."""
    _setup_vision_mock(monkeypatch)
    monkeypatch.setattr(settings, "uploads_dir", str(tmp_path))

    lat, lng = 26.8467, 80.9462
    now = datetime.now(timezone.utc)
    db = _FakeVerifyDB(lat=lat, lng=lng)
    db.tasks.append(
        {
            "id": 2,
            "grievance_id": 1,
            "category": "drain_blockage",
            "summary": "Drain cleared",
            "urgency": "high",
            "status": "open",
            "needs_review": False,
            "escalation_level": 0,
            "created_at": now - timedelta(hours=2),
        }
    )
    monkeypatch.setattr("app.verification.router.get_conn", db.connect)
    client = TestClient(app)

    good_after = _make_jpeg(lat=lat, lng=lng, taken_at=now - timedelta(minutes=5))

    # Citizen confirms task 1; officer has not approved it
    client.post(
        "/tasks/1/evidence",
        data={"kind": "after"},
        files={"file": ("a1.jpg", good_after, "image/jpeg")},
    )
    r1 = client.post("/tasks/1/citizen-confirm", json={"resolved": True})
    assert r1.json()["outcome"] == "review"
    assert db.tasks[0]["status"] == "open"
    assert db.grievances[0]["status"] == "open"

    # Citizen confirms task 2; parent still requires officer approval
    client.post(
        "/tasks/2/evidence",
        data={"kind": "after"},
        files={"file": ("a2.jpg", good_after, "image/jpeg")},
    )
    r2 = client.post("/tasks/2/citizen-confirm", json={"resolved": True})
    assert r2.json()["outcome"] == "review"
    assert db.tasks[1]["status"] == "open"
    assert db.grievances[0]["status"] == "open"

print('ok')