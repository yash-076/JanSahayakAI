"""Tests for Admin endpoints: GET /stats/departments and GET /audit."""

from contextlib import contextmanager
from typing import Any

from fastapi.testclient import TestClient

from app.main import app


class _FakeAdminCursor:
    def __init__(self) -> None:
        self._one: dict[str, Any] | None = None
        self._many: list[dict[str, Any]] = []

    def __enter__(self) -> "_FakeAdminCursor":
        return self

    def __exit__(self, *args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split())
        self._one = None
        self._many = []
        if "FROM departments d LEFT JOIN tasks t" in q:
            self._many = [
                {
                    "department_code": "PWD",
                    "department_name": "Public Works",
                    "total_tasks": 10,
                    "open_count": 6,
                    "closed_count": 4,
                    "reopened_count": 1,
                    "overdue_count": 2,
                }
            ]
        elif "FROM grievances" in q:
            self._one = {
                "total_complaints": 20,
                "auto_routed": 18,
                "sent_to_review": 2,
            }
        elif "parent_work_orders" in q:
            self._one = {"parent_work_orders": 18}
        elif "FROM tasks" in q and "unclustered_tasks" in q:
            self._one = {
                "total_tasks": 22,
                "unclustered_tasks": 7,
                "cluster_count": 1,
            }
        elif "FROM audit_log" in q:
            self._many = [
                {
                    "id": 1,
                    "actor": "system",
                    "action": "routed",
                    "entity": "grievance",
                    "entity_id": "JS-1000",
                    "detail": {},
                    "created_at": "2026-12-06T00:00:00Z",
                }
            ]

    def fetchone(self) -> dict[str, Any] | None:
        return self._one

    def fetchall(self) -> list[dict[str, Any]]:
        return self._many


class _FakeAdminConn:
    def cursor(self) -> _FakeAdminCursor:
        return _FakeAdminCursor()

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass


@contextmanager
def _fake_connect():
    yield _FakeAdminConn()


def test_stats_departments_and_audit(monkeypatch) -> None:
    """GET /stats/departments and GET /audit return expected metrics and filtered logs."""
    monkeypatch.setattr("app.routing.router.get_conn", _fake_connect)
    client = TestClient(app)

    r_stats = client.get("/stats/departments")
    assert r_stats.status_code == 200
    data = r_stats.json()
    assert data["departments"][0]["reopen_rate_pct"] == 10.0
    assert data["departments"][0]["sla_adherence_pct"] == 80.0
    assert data["impact"]["work_orders_after_clustering"] == 18
    assert data["impact"]["duplicate_reduction_pct"] == 18.2

    r_aud = client.get("/audit?entity=grievance&action=routed")
    assert r_aud.status_code == 200
    assert len(r_aud.json()) == 1
    assert r_aud.json()[0]["entity_id"] == "JS-1000"
