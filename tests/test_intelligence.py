"""Quality, resolution guidance, and shared intake regression checks."""
from io import BytesIO
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from app.core.config import settings
from app.core.llm import register_mock
from app.intelligence.quality import score_transcripts
from app.intelligence.service import estimate_resolution
from app.intake.photo import PhotoDraft, analyze_photo
from app.main import app


def test_word_error_rate_counts_edits_and_insertions():
    result = score_transcripts([{"reference": "water is off", "hypothesis": "water was off today"}])
    assert result["word_errors"] == 2
    assert result["reference_words"] == 3
    assert result["wer"] == .6667
    assert score_transcripts([{"reference": "Hello!", "hypothesis": "hello"}])["wer"] == 0
    assert score_transcripts([{"reference": "पानी नहीं है", "hypothesis": "पानी नहीं है"}])["wer"] == 0
    assert score_transcripts([{"reference": "पानी नहीं है।", "hypothesis": "पानी नहीं है"}])["wer"] == 0
    assert score_transcripts([{"reference": "water", "hypothesis": "water supply is off"}])["wer"] > 1


def test_empty_reference_is_rejected():
    with pytest.raises(ValueError):
        score_transcripts([{"reference": "   ", "hypothesis": "hello"}])


def test_historical_estimate_requires_comparable_history():
    task = {"urgency": "high", "sla_due_at": "2026-12-10"}
    empty = estimate_resolution(task, [])
    assert empty["historical"] is None
    assert empty["sla_hours"] == settings.sla_hours["high"]
    short = estimate_resolution(task, [2, 4, 6, 8])
    assert short["historical"] is None
    full = estimate_resolution(task, [-2, 0, 2, 4, 6, 8, 10])
    assert full["sample_count"] == 5
    assert full["historical"]["median_hours"] == 6
    assert full["historical"]["lower_hours"] == 4
    assert full["historical"]["upper_hours"] == 8


def test_photo_is_editable_draft_and_not_submitted(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "mock")
    register_mock(PhotoDraft, lambda _: PhotoDraft(observations=["A damaged surface is visible"], complaint_draft="Please inspect this damaged road", uncertainty="Location and duration must be provided", confidence=.7))
    buffer = BytesIO()
    Image.new("RGB", (40, 40), "gray").save(buffer, format="PNG")
    response = TestClient(app).post("/intake/photo/analyze", files={"image": ("road.png", buffer.getvalue(), "image/png")}, data={"language": "en"})
    assert response.status_code == 200
    assert response.json()["requires_confirmation"] is True
    assert "session_id" not in response.json()
    assert response.json()["uncertainty"]


def test_invalid_image_rejected_before_provider_call(monkeypatch):
    monkeypatch.setattr("app.intake.photo.get_structured", lambda _: pytest.fail("Invalid images must not reach AI"))
    with pytest.raises(ValueError):
        analyze_photo(b"not an image", "", "en")


def test_voice_preview_never_creates_a_complaint(monkeypatch):
    monkeypatch.setattr("app.intake.router.transcribe", lambda *args: {"text": "पानी नहीं आ रहा", "language": "hi", "confidence": .5})
    monkeypatch.setattr("app.intake.router.get_conn", lambda: pytest.fail("Preview must not touch the database"))
    result = TestClient(app).post("/speech/transcribe", files={"audio": ("test.webm", b"audio", "audio/webm")}, data={"dialect": "awadhi"})
    assert result.status_code == 200
    assert result.json()["requires_confirmation"]
    assert result.json()["dialect_validation"] == "not_evaluated"


@pytest.mark.parametrize("payload", [{"text": "   "}, {"text": "issue", "lat": 100}, {"text": "x" * 10001}])
def test_bad_intake_never_reaches_database(monkeypatch, payload):
    monkeypatch.setattr("app.intake.router.get_conn", lambda: pytest.fail("Invalid input reached database"))
    assert TestClient(app).post("/intake/start", json=payload).status_code == 422


def test_workflow_cannot_skip_verification():
    response = TestClient(app).post("/tasks/1/workflow", json={"officer": "test", "status": "closed", "note": "done"})
    assert response.status_code == 422


def test_cluster_update_cannot_bypass_individual_verification():
    from app.clusters.service import update_cluster_status
    with pytest.raises(ValueError, match="verification"):
        update_cluster_status(None, 1, "closed", "test")


def test_benchmark_measures_category_desk_and_critical_recall(monkeypatch):
    from contextlib import contextmanager
    from app.intake.schemas import Extraction, Issue, Category, Urgency

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, *args): pass
        def fetchall(self): return [{"category": "power_fault", "department_code": "ELEC"}]
    class Connection:
        def cursor(self): return Cursor()
    @contextmanager
    def connection(): yield Connection()
    monkeypatch.setattr("app.intelligence.router.get_conn", connection)
    monkeypatch.setattr("app.intelligence.router.extract", lambda _: Extraction(
        issues=[Issue(category=Category.power_fault, sub_type="live_wire", urgency=Urgency.critical, summary="Exposed wire", confidence=.9)],
        language="en", overall_confidence=.9))
    response = TestClient(app).post("/quality/routing", json={"samples": [{"text": "An exposed wire is sparking", "category": "power_fault", "urgency": "critical", "department": "ELEC"}]})
    assert response.status_code == 200
    data = response.json()
    assert data["category_accuracy"] == data["routing_accuracy"] == data["critical_recall"] == 1
    assert data["samples"][0]["predicted_departments"] == ["ELEC"]


def test_seasonal_comparison_requires_a_prior_year_baseline():
    from datetime import datetime, timezone
    from app.intelligence.service import seasonal_context
    now = datetime(2026, 12, 8, tzinfo=timezone.utc)
    rows = [{"category": "water_supply", "created_at": now}]
    assert not seasonal_context(rows, now)["available"]
    rows += [{"category": "water_supply", "created_at": datetime(2025, 12, 3, tzinfo=timezone.utc)} for _ in range(5)]
    comparison = seasonal_context(rows, now)
    assert comparison["available"]
    assert comparison["comparisons"][0]["current"] == 1
    assert comparison["comparisons"][0]["previous"] == 5
    assert comparison["comparisons"][0]["change_percent"] == -80


@pytest.mark.parametrize('evidence,confidence,expected', [('due to flood',.95,True),('invented overflowing drain',.95,False),('due to flood',.2,False)])
def test_benchmark_scores_grounded_supporting_department_like_real_routing(monkeypatch,evidence,confidence,expected):
    from contextlib import contextmanager
    from app.intake.schemas import Extraction, Issue, SupportingAction
    class Cursor:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def execute(self,*args): pass
        def fetchall(self): return [{'category':'power_fault','department_code':'ELEC'},{'category':'flooding','department_code':'WATER'}]
    class Connection:
        def cursor(self): return Cursor()
    @contextmanager
    def connection(): yield Connection()
    monkeypatch.setattr('app.intelligence.router.get_conn',connection)
    monkeypatch.setattr('app.intelligence.router.extract',lambda _:Extraction(issues=[Issue(category='power_fault',sub_type='fallen_pole',urgency='high',summary='Pole fallen due to flood',confidence=.95,
        supporting_actions=[SupportingAction(category='flooding',summary='Assess flood impact',reason='Flood-damaged site',evidence=evidence,confidence=confidence)])],language='en',overall_confidence=.95))
    response=TestClient(app).post('/quality/routing',json={'samples':[{'text':'Electricity pole has fallen due to flood','category':'flooding','urgency':'high','department':'WATER'}]})
    assert response.status_code==200,response.text
    sample=response.json()['samples'][0]
    assert sample['correct']==expected and sample['department_correct']==expected
    assert ('WATER' in sample['predicted_departments'])==expected
