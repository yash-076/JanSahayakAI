"""Bhojpuri app support with explicit Hindi-provider compatibility and review."""
import httpx
from fastapi.testclient import TestClient
from app.core.config import settings
from app.core.llm import register_mock
from app.intake.schemas import FollowUp, Extraction, Issue, Category, Urgency
from app.intake.masking import mask_pii
from app.main import app
from tests.test_intake_sessions import _FakeSessionDB


def test_bhojpuri_preview_uses_hindi_hint_and_requires_review(monkeypatch):
    captured=[]
    def transcribe(audio,filename,hint):
        captured.append(hint)
        return {'text':'हमरा मोहल्ला में पानी नइखे आवत।','language':'hi','confidence':.5}
    monkeypatch.setattr('app.intake.router.transcribe',transcribe)
    response=TestClient(app).post('/speech/transcribe',files={'audio':('sample.webm',b'audio','audio/webm')},data={'dialect':'bhojpuri','language_hint':'en'})
    assert response.status_code==200
    data=response.json()
    assert captured==['hi']
    assert data['dialect']=='bhojpuri'
    assert data['dialect_validation']=='not_evaluated'
    assert data['requires_confirmation'] is True
    assert data['transcription_language_hint']=='hi'


def test_selected_bhojpuri_persists_across_followup_and_classification(monkeypatch):
    db=_FakeSessionDB()
    monkeypatch.setattr(settings,'llm_provider','mock')
    monkeypatch.setattr('app.intake.router.get_conn',db.connect)
    prompts=[]
    def followup(prompt):
        text=prompt.to_string();prompts.append(text)
        assert 'Selected language/dialect: bhojpuri' in text
        done='काल्ह' in text
        return FollowUp(complete=done,missing_fields=[] if done else ['urgency_detail'],next_question=None if done else 'ई दिक्कत कब से बा?',language='bhojpuri')
    def extraction(prompt):
        assert 'Selected language/dialect: bhojpuri' in prompt.to_string()
        return Extraction(issues=[Issue(category=Category.water_supply,sub_type='no_water',urgency=Urgency.normal,summary='पानी के आपूर्ति बंद बा',confidence=.9)],location_text='लंका, वाराणसी',language='bhojpuri',overall_confidence=.9)
    register_mock(FollowUp,followup);register_mock(Extraction,extraction)
    client=TestClient(app)
    first=client.post('/intake/start',json={'text':'हमरा मोहल्ला लंका में पानी नइखे आवत।','dialect':'bhojpuri','input_mode':'voice','lat':25.28,'lng':83.0})
    assert first.status_code==200 and first.json()['language']=='bhojpuri'
    sid=first.json()['session_id']
    assert db.sessions[sid]['turns'][0]['dialect']=='bhojpuri'
    second=client.post('/intake/'+sid+'/reply',json={'text':'काल्ह से पानी नइखे आवत।'})
    assert second.status_code==200 and second.json()['done']
    assert second.json()['tasks'][0]['category']=='water_supply'
    assert len(prompts)==2


def test_bhojpuri_name_introductions_are_masked_without_losing_locations():
    masked,_=mask_pii('हमार नाम रमेश कुमार बा। लंका, वाराणसी में पानी नइखे आवत। फोन 9876543210')
    assert 'रमेश कुमार' not in masked and '9876543210' not in masked
    assert 'लंका' in masked and 'वाराणसी' in masked
    roman,_=mask_pii('Hamar naam Ramesh Kumar ba, Lanka Varanasi me paani naikhe awat.')
    assert 'Ramesh Kumar' not in roman and 'Lanka' in roman


def test_quality_request_accepts_bhojpuri():
    from app.intelligence.router import QualityRequest
    request=QualityRequest(dialect='bhojpuri',samples=[{'reference':'पानी नइखे आवत','hypothesis':'पानी नइखे आवत'}])
    assert request.dialect=='bhojpuri'
