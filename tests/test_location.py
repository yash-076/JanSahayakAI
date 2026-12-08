"""Grounded place resolution, privacy, confirmation and clustering safeguards."""
import httpx
import pytest
from fastapi.testclient import TestClient
from app.core.config import settings
from app.core.llm import register_mock
from app.intake.location import LocationMention, resolve_location, search_places, _cache
from app.main import app


def mock_mention(monkeypatch, **kwargs):
    monkeypatch.setattr(settings, 'llm_provider', 'mock')
    register_mock(LocationMention, lambda _: LocationMention(**kwargs))


def test_text_or_transcript_maps_the_issue_location(monkeypatch):
    mock_mention(monkeypatch, source_phrases=['गोविंद नगर'], search_query='Govind Nagar', precision='area')
    queries=[]
    def search(query):
        queries.append(query)
        return [{'label':'Govind Nagar Road, Kanpur', 'lat':26.45,'lng':80.30,'precision':'street'}]
    monkeypatch.setattr('app.intake.location.search_places', search)
    result=resolve_location('गोविंद नगर में कल से पानी नहीं आ रहा है', 'Kanpur Nagar')
    assert result['status']=='candidates'
    assert queries==['Govind Nagar, Kanpur Nagar']
    assert result['candidates'][0]['lat']==26.45
    assert result['candidates'][0]['precision']=='area'


def test_explicit_city_overrides_default_district(monkeypatch):
    mock_mention(monkeypatch,source_phrases=['Hazratganj','Lucknow'],search_query='Hazratganj Lucknow',explicit_city=True,precision='area')
    queries=[]
    monkeypatch.setattr('app.intake.location.search_places',lambda q:queries.append(q) or [])
    result=resolve_location('A drain is blocked in Hazratganj, Lucknow.', 'Kanpur Nagar')
    assert queries==['Hazratganj Lucknow']
    assert result['status']=='not_found'


@pytest.mark.parametrize('evidence,query', [(['my house'],'my house'), (['invented place'],'invented place'),([],None)])
def test_vague_or_ungrounded_places_never_reach_geocoder(monkeypatch,evidence,query):
    mock_mention(monkeypatch,source_phrases=evidence,search_query=query)
    monkeypatch.setattr('app.intake.location.search_places',lambda q:pytest.fail('Ungrounded query must not be sent'))
    assert resolve_location('There is no water in my house.',None)['status']=='needs_details'


def test_multiple_issue_locations_require_clarification(monkeypatch):
    mock_mention(monkeypatch,multiple_issue_locations=True)
    monkeypatch.setattr('app.intake.location.search_places',lambda q:pytest.fail('Do not select one of multiple issue locations'))
    assert resolve_location('No water in Kakadeo and a road problem in Aliganj.',None)['status']=='multiple_locations'


def test_map_outage_does_not_invent_a_pin(monkeypatch):
    mock_mention(monkeypatch,source_phrases=['Kanpur'],search_query='Kanpur',explicit_city=True)
    def unavailable(_):raise httpx.ConnectError('offline')
    monkeypatch.setattr('app.intake.location.search_places',unavailable)
    result=resolve_location('A pothole in Kanpur.',None)
    assert result['status']=='unavailable'
    assert result['candidates']==[]


def test_named_address_survives_a_map_outage_for_explicit_confirmation(monkeypatch):
    mock_mention(monkeypatch, source_phrases=['B block govind nagar', 'kanpur'],
                 search_query='Govind Nagar Kanpur', explicit_city=True, precision='area')
    def unavailable(_):
        raise httpx.ConnectError('offline')
    monkeypatch.setattr('app.intake.location.search_places', unavailable)
    result = resolve_location('B block govind nagar, kanpur me 2 din se paani ki samasya hai', None)
    assert result['status'] == 'unavailable'
    assert result['written_location'] == {
        'label': 'B block govind nagar, kanpur', 'source': 'confirmed_text',
        'precision': 'unknown', 'source_phrases': ['B block govind nagar', 'kanpur'],
    }
    assert 'lat' not in result['written_location']


def test_written_location_confirmation_must_be_grounded_and_unmapped():
    from app.core.errors import confirmed_text_location, LocationRequired
    resolution = {'source': 'confirmed_text', 'precision': 'unknown',
                  'label': 'Govind Nagar, Kanpur', 'source_phrases': ['Govind Nagar', 'Kanpur']}
    assert confirmed_text_location(resolution, 'No water in Govind Nagar, Kanpur') == resolution['label']
    with pytest.raises(LocationRequired):
        confirmed_text_location(resolution, 'No water here')
    with pytest.raises(LocationRequired):
        confirmed_text_location({**resolution, 'precision': 'pin'}, 'Govind Nagar, Kanpur')


def test_confirmed_location_does_not_hide_other_missing_complaint_details():
    from app.intake.schemas import FollowUp
    from app.intake.sessions import enforce_location
    result = enforce_location(FollowUp(
        complete=False, missing_fields=['location', 'urgency_detail'],
        next_question='Where is the problem?', language='en',
    ), True)
    assert result.complete is False
    assert result.missing_fields == ['urgency_detail']
    assert 'When did this start' in result.next_question


def test_personal_details_are_masked_before_extraction(monkeypatch):
    monkeypatch.setattr(settings,'llm_provider','mock')
    def inspect(messages):
        text=str(messages)
        assert '9876543210' not in text
        assert '<PHONE>' in text
        return LocationMention()
    register_mock(LocationMention,inspect)
    assert resolve_location('Call 9876543210 about a drain issue.',None)['status']=='needs_details'


def test_photon_coordinates_validated_and_query_cached(monkeypatch):
    _cache.clear();calls=[]
    def get(url,**kwargs):
        calls.append(kwargs)
        assert kwargs['headers']['User-Agent'].startswith('JanSahayakAI')
        return httpx.Response(200,request=httpx.Request('GET',url),json={'features':[
            {'properties':{'name':'Kakadeo','city':'Kanpur','countrycode':'IN','osm_value':'suburb'},'geometry':{'coordinates':[80.29,26.45]}},
            {'properties':{'name':'Wrong country','countrycode':'US'},'geometry':{'coordinates':[-74,40]}},
            {'properties':{'name':'Invalid point','countrycode':'IN'},'geometry':{'coordinates':[999,999]}}
        ]})
    monkeypatch.setattr('app.intake.location.httpx.get',get)
    result=search_places('Kakadeo Kanpur')
    assert result[0]['lat']==26.45 and result[0]['lng']==80.29
    assert len(result)==1
    assert search_places('Kakadeo Kanpur')==result
    assert len(calls)==1
    _cache.clear()


def test_area_matches_do_not_cluster_as_exact_incidents():
    from app.clusters.service import assign_cluster
    class Cursor:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def execute(self,*args):pass
        def fetchone(self):return {'has_embedding':True,'embedding_text':'[0]','location':'point','location_resolution':{'precision':'area'}}
    class Connection:
        def cursor(self):return Cursor()
    assert assign_cluster(Connection(),1)['reason']=='approximate_location'


@pytest.mark.parametrize('payload',[
    {'text':'issue','lat':26.4},
    {'text':'issue','location_resolution':{'source':'confirmed_geocoder','precision':'area'}},
    {'text':'issue','lat':26.4,'lng':80.3,'location_resolution':{'source':'confirmed_geocoder','precision':'pin'}}
])
def test_invalid_location_confirmation_is_rejected(payload):
    assert TestClient(app).post('/intake/start',json=payload).status_code==422


def test_location_prepositions_are_not_masked_as_person_names():
    from app.intake.masking import mask_pii
    assert 'Govind Nagar' in mask_pii('I am in Govind Nagar, Kanpur. A drain is blocked.')[0]
    assert 'Hazratganj' in mask_pii('I am near Hazratganj, Lucknow.')[0]
    assert 'Rahul Sharma' not in mask_pii('My name is Rahul Sharma.')[0]


def test_fuzzy_shared_words_do_not_make_a_location_match():
    from app.intake.location import relevant, coarse_query
    query=coarse_query('Govind Nagar B Block Kanpur')
    assert query=='Govind Nagar Kanpur'
    assert not relevant(query, {'name':'Guru Govind Singh Cricket Stadium','street':'P Block','district':'Naveen Nagar','city':'Kanpur'})
    assert relevant(query, {'name':'Govind Nagar Road','city':'Kanpur'})


def test_name_masking_preserves_following_place_clues():
    from app.intake.masking import mask_pii
    masked,_=mask_pii('My name is Rahul Sharma from Govind Nagar, Kanpur.')
    assert 'Rahul Sharma' not in masked and 'Govind Nagar' in masked
    assert 'Govind Nagar' in mask_pii('Main Govind Nagar se bol raha hun.')[0]
    assert 'गोविंद नगर' in mask_pii('मैं गोविंद नगर से बोल रहा हूँ।')[0]
    assert 'रमेश कुमार' not in mask_pii('मेरा नाम रमेश कुमार है।')[0]
