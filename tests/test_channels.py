"""Signed channel entry, consent, confirmed locations and safe provider boundaries."""
from contextlib import contextmanager
import time
import uuid
from unittest.mock import MagicMock
from xml.etree import ElementTree as ET
from urllib.parse import urlencode

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.core.config import settings
from app.channels import provider, service, voice
from app.intake import sessions

ACCOUNT = 'AC' + '0' * 32
BASE = 'https://channels.example.test'
WA = 'whatsapp:+15555550100'
PEER = 'whatsapp:+15555550101'
MESSAGE = 'SM' + '1' * 32
CALL = 'CA' + '2' * 32


@pytest.fixture
def configured(monkeypatch):
    for key, value in {'twilio_enabled':True, 'twilio_account_sid':ACCOUNT, 'twilio_auth_token':'test-token',
                       'twilio_public_base_url':BASE, 'twilio_whatsapp_from':WA, 'twilio_phone_number':'+15555550100'}.items():
        monkeypatch.setattr(settings, key, value)


def signed(client, path, data):
    fields = {'AccountSid':ACCOUNT, **data}
    return client.post(path, data=fields, headers={'X-Twilio-Signature':provider.signature(BASE + path, fields)})


def test_signature_matches_twilio_published_vector(monkeypatch):
    # https://www.twilio.com/docs/usage/security
    monkeypatch.setattr(settings, 'twilio_auth_token', '12345')
    params = {'CallSid':'CA1234567890ABCDE','Caller':'+14158675310','Digits':'1234','From':'+14158675310','To':'+18005551212'}
    assert provider.signature('https://example.com/myapp.php?foo=1&bar=2', params) == 'L/OH5YylLD5NRKLltdqwSvS0BnU='


@pytest.mark.parametrize('method', ['GET', 'POST'])
@pytest.mark.parametrize('direction', ['inbound', 'outbound-api', 'outbound-dial'])
def test_voice_entry_accepts_signed_get_post_and_both_call_directions(configured, monkeypatch, method, direction):
    captured = []
    @contextmanager
    def connection():
        yield None
    def conversation(*args):
        captured.append(args)
        return {'version': 0, 'state': {'stage': 'consent'}}
    monkeypatch.setattr('app.channels.router.get_conn', connection)
    monkeypatch.setattr('app.channels.router.conversation', conversation)
    external, number = '+15555550101', settings.twilio_phone_number
    fields = {'AccountSid': ACCOUNT, 'CallSid': CALL, 'Direction': direction,
              'From': external if direction == 'inbound' else number,
              'To': number if direction == 'inbound' else external}
    path = '/webhooks/twilio/voice'
    client = TestClient(app)
    if method == 'GET':
        path += '?' + urlencode(fields)
        response = client.get(path, headers={'X-Twilio-Signature': provider.signature(BASE + path, {})})
    else:
        response = signed(client, path, fields)
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('application/xml')
    assert ET.fromstring(response.text).find('Gather') is not None
    assert captured[0][1:] == ('voice', CALL, external, number)


def test_voice_get_signature_covers_exact_query_and_account(configured, monkeypatch):
    monkeypatch.setattr('app.channels.router.get_conn', lambda: pytest.fail('Untrusted GET reached database'))
    fields = {'AccountSid': ACCOUNT, 'CallSid': CALL, 'Direction': 'inbound',
              'From': '+15555550101', 'To': settings.twilio_phone_number}
    path = '/webhooks/twilio/voice?' + urlencode(fields)
    headers = {'X-Twilio-Signature': provider.signature(BASE + path, {})}
    client = TestClient(app)
    assert client.get(path).status_code == 403
    assert client.get(path.replace('50101', '50102'), headers=headers).status_code == 403
    wrong_account = '/webhooks/twilio/voice?' + urlencode({**fields, 'AccountSid': 'AC' + '9' * 32})
    assert client.get(wrong_account, headers={'X-Twilio-Signature': provider.signature(BASE + wrong_account, {})}).status_code == 403


@pytest.mark.parametrize('direction,sender,recipient', [
    ('outbound-api', '+15555550101', '+15555550100'),
    ('inbound', '+15555550100', '+15555550101'),
    ('outbound-api', '+15555550999', '+15555550101'),
    ('unexpected', '+15555550101', '+15555550100'),
])
def test_voice_rejects_direction_and_number_mismatches(configured, monkeypatch, direction, sender, recipient):
    monkeypatch.setattr('app.channels.router.get_conn', lambda: pytest.fail('Invalid participant reached database'))
    response = signed(TestClient(app), '/webhooks/twilio/voice', {
        'CallSid': CALL, 'Direction': direction, 'From': sender, 'To': recipient,
    })
    assert response.status_code == 403


def test_outbound_recording_callback_without_direction_preserves_external_peer(configured):
    from app.channels.router import validate_participants
    assert validate_participants({'From': settings.twilio_phone_number, 'To': '+15555550101'}, 'voice') == (
        '+15555550101', settings.twilio_phone_number)


def test_json_voice_requests_remain_rejected(configured, monkeypatch):
    monkeypatch.setattr('app.channels.router.get_conn', lambda: pytest.fail('JSON reached database'))
    response = TestClient(app).post('/webhooks/twilio/voice', json={'CallSid': CALL})
    assert response.status_code == 415


def test_unsigned_wrong_account_and_mutated_form_cannot_reach_database(configured, monkeypatch):
    monkeypatch.setattr('app.channels.router.get_conn', lambda: pytest.fail('Untrusted webhook reached database'))
    client = TestClient(app)
    fields = {'AccountSid':ACCOUNT, 'From':PEER,'To':WA,'MessageSid':MESSAGE,'Body':'Road damaged'}
    assert client.post('/webhooks/twilio/whatsapp', data=fields).status_code == 403
    original = provider.signature(BASE+'/webhooks/twilio/whatsapp',fields)
    assert client.post('/webhooks/twilio/whatsapp', data={**fields,'Body':'changed'},headers={'X-Twilio-Signature':original}).status_code == 403
    assert signed(client,'/webhooks/twilio/whatsapp',{**fields,'AccountSid':'AC'+'9'*32}).status_code == 403
    assert signed(client,'/webhooks/twilio/whatsapp',{**fields,'To':'whatsapp:+15555550999'}).status_code == 403
    assert signed(client,'/webhooks/twilio/voice/poll?turn=0&wait=0',{'CallSid':CALL,'From':'+15555550101','To':'+15555550999'}).status_code == 403


def test_signature_uses_configured_origin_not_untrusted_forwarded_headers(configured, monkeypatch):
    accepted = []
    @contextmanager
    def conn():
        yield None
    monkeypatch.setattr('app.channels.router.get_conn', conn)
    monkeypatch.setattr('app.channels.router.conversation', lambda *args: {'id':'test'})
    monkeypatch.setattr('app.channels.router.enqueue', lambda *args: accepted.append(args))
    data={'AccountSid':ACCOUNT,'From':PEER,'To':WA,'MessageSid':MESSAGE,'Body':'Road damaged','ExtraFutureParameter':'retained'}
    result=TestClient(app).post('/webhooks/twilio/whatsapp',data=data,headers={'X-Twilio-Signature':provider.signature(BASE+'/webhooks/twilio/whatsapp',data),'X-Forwarded-Host':'attacker.test'})
    assert result.status_code == 200 and accepted
    assert ET.fromstring(result.text).tag == 'Response'


def test_disabled_channels_and_expired_audio_fail_closed(configured, monkeypatch):
    client=TestClient(app)
    audio_id=str(uuid.uuid4())
    assert client.get(f'/webhooks/twilio/audio/{audio_id}.wav?expires={int(time.time())-1}&token=bad').status_code == 403
    monkeypatch.setattr(settings,'twilio_enabled',False)
    assert signed(client,'/webhooks/twilio/whatsapp',{'From':PEER,'To':WA,'MessageSid':MESSAGE}).status_code == 503
    status=client.get('/channels/status').json()
    assert not status['enabled'] and not status['whatsapp_ready']
    assert settings.twilio_auth_token not in str(status)


def test_consent_precedes_ai_and_map_confirmation_precedes_registration(monkeypatch):
    monkeypatch.setattr(service,'resolve_location',lambda *args:pytest.fail('AI before consent'))
    original=service.initial_state('en')
    state=service.advance(None,original,'whatsapp',{'Body':'Leaking main has damaged the road in Lucknow'})
    assert state['stage']=='consent' and 'buffered' in state
    assert 'buffered' not in original
    candidate={'lat':26.85,'lng':80.94,'source':'confirmed_geocoder','precision':'area','label':'Hazratganj, Lucknow','provider':'Photon','query':'Hazratganj','osm_id':'1'}
    monkeypatch.setattr(service,'resolve_location',lambda *args:{'candidates':[candidate]})
    monkeypatch.setattr(sessions,'start',lambda *args,**kw:pytest.fail('Unconfirmed location registered'))
    state=service.advance(None,state,'whatsapp',{'Body':'AGREE'})
    assert state['stage']=='location_choice' and not state.get('location')
    captured={}
    def start(conn,**kwargs):
        captured.update(kwargs)
        return {'done':True,'session_id':'session','public_id':'JS-TEST','tasks':[],'departments':['PWD','WATER'],'needs_review':False}
    monkeypatch.setattr(sessions,'start',start)
    state=service.advance(None,state,'whatsapp',{'Body':'1'})
    assert state['stage']=='done' and state['public_id']=='JS-TEST'
    assert (captured['lat'],captured['lng'])==(26.85,80.94)
    assert captured['input_mode']=='twilio_whatsapp'
    assert captured['location_resolution']['precision']=='area'
    assert 'PWD' in state['prompt'] and 'WATER' in state['prompt']


def test_missing_location_is_not_waived_and_shared_pin_works(monkeypatch):
    monkeypatch.setattr(service,'resolve_location',lambda *args:{'candidates':[]})
    state={**service.initial_state('en'),'consented':True,'stage':'collect'}
    state=service.advance(None,state,'whatsapp',{'Body':'Water supply stopped for three days'})
    assert state['stage']=='collect' and not state.get('public_id')
    state=service.advance(None,state,'whatsapp',{'Body':'skip'})
    assert state['stage']=='collect' and not state.get('public_id')
    captured={}
    monkeypatch.setattr(sessions,'start',lambda conn,**kw:captured.update(kw) or {'done':False,'session_id':'s1','question':'Which pipeline is affected?'})
    state=service.advance(None,state,'whatsapp',{'Latitude':'26.85','Longitude':'80.94','Label':'Issue site'})
    assert state['stage']=='intake' and captured['location_resolution']['source']=='user_pin'
    with pytest.raises(ValueError):
        service.advance(None,state,'whatsapp',{'Latitude':'nan','Longitude':'0'})


def test_voice_note_requires_transcript_confirmation(monkeypatch):
    state={**service.initial_state('bhojpuri'),'consented':True,'stage':'collect'}
    monkeypatch.setattr(service,'download_media',lambda *args:(b'audio','audio/ogg'))
    hints=[]
    def transcribe(*args):
        hints.append(args[-1]);return {'text':'हमरा गली में पानी नइखे आवत','confidence':.9}
    monkeypatch.setattr(service,'transcribe',transcribe)
    monkeypatch.setattr(service,'resolve_location',lambda *args:pytest.fail('Unconfirmed transcript reached location AI'))
    state=service.advance(None,state,'whatsapp',{'NumMedia':'1','MediaUrl0':'test','MediaContentType0':'audio/ogg'})
    assert state['stage']=='confirm_content' and not state['draft']
    assert hints==['hi']
    monkeypatch.setattr(service,'resolve_location',lambda *args:{'candidates':[]})
    state=service.advance(None,state,'whatsapp',{'Body':'1'})
    assert state['stage']=='collect' and 'पानी' in state['draft']


def test_photo_requires_confirmed_draft_and_can_be_corrected(monkeypatch):
    state={**service.initial_state('en'),'consented':True,'stage':'collect'}
    monkeypatch.setattr(service,'download_media',lambda *args:(b'image','image/png'))
    from app.intake.photo import PhotoDraft
    monkeypatch.setattr(service,'analyze_photo',lambda *args:PhotoDraft(observations=['Road damage'],complaint_draft='Road surface damaged',uncertainty='Cause unknown',confidence=.9))
    monkeypatch.setattr(service,'resolve_location',lambda *args:{'candidates':[]})
    state=service.advance(None,state,'whatsapp',{'NumMedia':'1','MediaUrl0':'test','MediaContentType0':'image/png'})
    assert state['stage']=='confirm_content' and not state['draft']
    state=service.advance(None,state,'whatsapp',{'Body':'The footpath is damaged, not the road'})
    assert 'footpath' in state['draft'] and 'Road surface damaged' not in state['draft']


@pytest.mark.parametrize('mode,expected',[('twilio_whatsapp','whatsapp'),('twilio_voice','phone_call')])
def test_shared_pipeline_preserves_channel_provenance(monkeypatch,mode,expected):
    captured={}
    monkeypatch.setattr(sessions,'create_grievance',lambda conn,**kw:captured.update(kw) or {'public_id':'JS-TEST','tasks':[],'needs_review':False})
    sessions.finalize(MagicMock(),{'id':str(uuid.uuid4()),'lat':26.8,'lng':80.9,'input_mode':mode,'accumulated_raw':'Road issue','turns':[]})
    assert captured['channel']==expected


def test_voice_twiml_consent_recording_and_confirmation():
    welcome=ET.fromstring(voice.consent_twiml())
    assert welcome.find('Record') is None
    assert welcome.find('Gather').get('input')=='dtmf'
    collect=ET.fromstring(voice.render_voice({'version':1,'state':{'stage':'collect','language':'hi','consented':True,'prompt':'Describe the issue'}}))
    recording=collect.find('Record')
    assert recording is not None and recording.get('maxLength')=='55'
    assert 'recording?turn=1' in recording.get('recordingStatusCallback')
    assert collect.find('Say').get('voice')=='Polly.Aditi'
    confirm=ET.fromstring(voice.render_voice({'version':2,'state':{'stage':'confirm_content','prompt':'Please confirm','language':'en'}}))
    assert confirm.find('Gather').get('action').endswith('/voice/input?turn=2')
    assert confirm.find('Record') is None
    finished=ET.fromstring(voice.render_voice({'version':3,'state':{'stage':'done','prompt':'JS-TEST','language':'en'}}))
    assert finished.find('Hangup') is not None


def test_media_fetch_rejects_ssrf_and_cross_account_before_network(configured,monkeypatch):
    monkeypatch.setattr(provider.httpx,'Client',lambda *args,**kw:pytest.fail('Unsafe URL reached network'))
    for url in ['http://127.0.0.1/internal','https://attacker.test/media',f'https://api.twilio.com/2010-04-01/Accounts/AC{ "9"*32}/Recordings/RE{ "0"*32}.wav',f'https://api.twilio.com/2010-04-01/Accounts/{ACCOUNT}/Messages.json']:
        with pytest.raises(ValueError):
            provider.download_media(url,100)


def test_cdn_redirect_does_not_forward_credentials_and_size_is_bounded(configured,monkeypatch):
    requests=[]
    def handler(request):
        requests.append(request)
        if request.url.host=='api.twilio.com':
            return httpx.Response(302,headers={'Location':'https://mms.twiliocdn.com/signed-file'})
        return httpx.Response(200,content=b'1234567890',headers={'Content-Type':'audio/ogg'})
    original=httpx.Client
    monkeypatch.setattr(provider.httpx,'Client',lambda **kw:original(**kw,transport=httpx.MockTransport(handler)))
    url=f'https://api.twilio.com/2010-04-01/Accounts/{ACCOUNT}/Messages/{MESSAGE}/Media/ME'+ '3'*32
    assert provider.download_media(url,20)==(b'1234567890','audio/ogg')
    assert 'authorization' in requests[0].headers
    assert 'authorization' not in requests[1].headers
    with pytest.raises(ValueError):
        provider.download_media(url,5)


def test_invalid_voice_confirmation_cannot_be_treated_as_corrected_text(configured, monkeypatch):
    @contextmanager
    def connection():
        yield None
    monkeypatch.setattr('app.channels.router.get_conn', connection)
    monkeypatch.setattr('app.channels.router.call_conversation',lambda *args:{'id':'test','version':2,'state':{'stage':'confirm_content','consented':True,'language':'en','prompt':'Press 1 to confirm or 2 to repeat'}})
    monkeypatch.setattr('app.channels.router.enqueue',lambda *args:pytest.fail('Invalid keypad selection reached queue'))
    fields={'CallSid':CALL,'From':'+15555550101','To':'+15555550100','Digits':'3'}
    result=signed(TestClient(app),'/webhooks/twilio/voice/input?turn=2',fields)
    assert result.status_code==200
    assert ET.fromstring(result.text).find('Gather') is not None


def test_failed_recording_preserves_draft_and_expired_prompt_uses_female_fallback():
    original={'stage':'intake','consented':True,'language':'en','draft':'Water supply issue','session_id':'existing'}
    result=service.advance(None,original,'voice',{},'recording_failed')
    assert result['draft']==original['draft'] and result['stage']=='intake'
    assert result['session_id']=='existing' and 'record again' in result['prompt']
    result.update(audio_id=str(uuid.uuid4()),audio_expires=int(time.time())-1)
    rendered=ET.fromstring(voice.render_voice({'version':3,'state':result}))
    assert rendered.find('Play') is None
    assert rendered.find('Say').get('voice')=='Polly.Aditi'


def test_bad_public_origin_is_unconfigured_instead_of_crashing(configured,monkeypatch):
    monkeypatch.setattr(settings,'twilio_public_base_url','https://example.test:not-a-port')
    assert not provider.readiness()['public_url_configured']


def test_media_redirect_to_private_or_untrusted_host_is_blocked(configured,monkeypatch):
    requests=[]
    def handler(request):
        requests.append(request)
        return httpx.Response(302,headers={'location':'https://127.0.0.1/internal'})
    original=httpx.Client
    monkeypatch.setattr(provider.httpx,'Client',lambda **kw:original(**kw,transport=httpx.MockTransport(handler)))
    url=f'https://api.twilio.com/2010-04-01/Accounts/{ACCOUNT}/Recordings/RE'+ '3'*32 + '.wav'
    with pytest.raises(ValueError):
        provider.download_media(url,100)
    assert len(requests)==1 and requests[0].url.host=='api.twilio.com'
