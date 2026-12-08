"""Telegram's private-chat boundary, consent, media and direct delivery."""
from contextlib import contextmanager
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.channels import telegram, service, worker
from app.core.config import settings
from app.main import app


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(settings, 'telegram_enabled', True)
    monkeypatch.setattr(settings, 'telegram_bot_token', '123456:synthetic_token_for_offline_tests')


def update(text='', **fields):
    return {'update_id': 1, 'message': {'chat': {'type': 'private', 'id': 42},
            'from': {'id': 42, 'is_bot': False}, 'text': text, **fields}}


def test_private_boundary_and_commands():
    assert telegram.normalize(update('/start hello')) == ('42', {'Body': 'start'})
    assert telegram.normalize(update('/cancel@DemoBot'))[1]['Body'] == 'cancel'
    for chat_type in ['group', 'supergroup', 'channel']:
        assert telegram.normalize(update(chat={'type': chat_type, 'id': 42})) is None
    assert telegram.normalize(update(**{'from': {'id': 43}})) is None
    assert telegram.normalize(update(**{'from': {'id': 42, 'is_bot': True}})) is None
    assert telegram.normalize({'update_id': 1, 'edited_message': update('edit')['message']}) is None


def test_consent_then_pin_registers_as_telegram(monkeypatch):
    monkeypatch.setattr(service, 'resolve_location', lambda *args: pytest.fail('AI before consent'))
    state = service.advance(None, service.initial_state('en'), 'telegram', {'Body': 'Street light broken'})
    assert state['stage'] == 'consent' and state['buffered']['Body'] == 'Street light broken'
    monkeypatch.setattr(service, 'resolve_location', lambda *args: {})
    state = service.advance(None, state, 'telegram', {'Body': 'AGREE'})
    assert state['stage'] == 'collect' and 'postal PIN' in state['prompt']
    captured = {}
    monkeypatch.setattr(service.sessions, 'start', lambda conn, **kw: captured.update(kw) or {
        'done': True, 'public_id': 'JS-TEST', 'departments': ['ELECTRICITY']})
    payload = telegram.normalize(update(location={'latitude': 26.85, 'longitude': 80.94}))[1]
    state = service.advance(None, state, 'telegram', payload)
    assert state['public_id'] == 'JS-TEST' and state['stage'] == 'done'
    assert captured['input_mode'] == 'telegram'
    assert captured['location_resolution']['provider'] == 'Telegram location share'
    assert 'NEW' in state['prompt']


def test_media_waits_for_consent_and_confirmation(monkeypatch):
    calls = []
    monkeypatch.setattr(telegram, 'download_media', lambda *args: calls.append(args) or (b'ogg', 'application/octet-stream'))
    monkeypatch.setattr(service, 'transcribe', lambda *args: {'text': 'Broken street light', 'confidence': .99})
    payload = telegram.normalize(update(voice={'file_id': 'file1', 'mime_type': 'audio/ogg'}))[1]
    state = service.advance(None, service.initial_state('en'), 'telegram', payload)
    assert not calls and state['stage'] == 'consent'
    state = service.advance(None, state, 'telegram', {'Body': 'AGREE'})
    assert len(calls) == 1 and state['stage'] == 'confirm_content'
    assert 'Telegram' in state['prompt'] and not state.get('public_id')
    photo = telegram.normalize(update(photo=[{'file_id': 'small'}, {'file_id': 'large'}]))[1]
    assert photo['MediaUrl0'] == 'large' and photo['MediaContentType0'] == 'image/jpeg'
    unsupported = telegram.normalize(update(sticker={'file_id': 's'}))[1]
    assert unsupported['Unsupported']
    assert 'not supported' in service.advance(None, {'consented': True, 'language': 'en'}, 'telegram', unsupported)['prompt']


def test_delivery_is_plain_text_and_recipient_checked(configured, monkeypatch):
    calls = []
    monkeypatch.setattr(telegram, 'api', lambda method, data: calls.append((method, data)) or {'message_id': 7})
    assert telegram.send_message('123456', '42', '<b>issue</b>') == 'telegram:123456:42:7'
    assert calls == [('sendMessage', {'chat_id': 42, 'text': '<b>issue</b>'})]
    with pytest.raises(ValueError):
        telegram.send_message('different_bot', '42', 'issue')
    with pytest.raises(ValueError):
        telegram.send_message('123456', '-42', 'issue')


def test_media_path_and_stream_limits(configured, monkeypatch):
    monkeypatch.setattr(telegram, 'api', lambda *args: {'file_path': '../secret'})
    with pytest.raises(ValueError, match='Unsafe'):
        telegram.download_media('file', 10)
    monkeypatch.setattr(telegram, 'api', lambda *args: {'file_path': 'voice/file.oga'})
    @contextmanager
    def stream(*args, **kwargs):
        yield httpx.Response(200, content=b'123456', request=httpx.Request('GET', 'https://example.test'))
    monkeypatch.setattr(telegram.httpx, 'stream', stream)
    with pytest.raises(ValueError):
        telegram.download_media('file', 5)


def test_poll_commits_cursor_after_enqueuing_and_ignores_groups(configured, monkeypatch):
    conn = MagicMock()
    cur = conn.cursor.return_value.__enter__.return_value
    cur.fetchone.return_value = {'next_update_id': 1}
    @contextmanager
    def tx():
        yield conn
    monkeypatch.setattr(telegram, 'get_conn', tx)
    requests = []
    batch = [update('issue'), {**update(chat={'type': 'group', 'id': 42}), 'update_id': 2}]
    monkeypatch.setattr(telegram, 'api', lambda method, data: requests.append(data) or batch)
    monkeypatch.setattr(telegram, 'conversation', lambda *args: {'id': 'conv'})
    enqueued = []
    monkeypatch.setattr(telegram, 'enqueue', lambda *args: enqueued.append(args))
    assert telegram.poll_once()
    assert requests[0]['offset'] == 1 and len(enqueued) == 1
    assert enqueued[0][2] == 'telegram:123456:1'
    assert any('UPDATE telegram_poll_offsets' in call.args[0] and call.args[1] == (3, '123456') for call in cur.execute.call_args_list)
    # A failed enqueue never executes the cursor UPDATE; get_conn rolls back.
    cur.reset_mock()
    monkeypatch.setattr(telegram, 'enqueue', lambda *args: (_ for _ in ()).throw(RuntimeError('db failure')))
    with pytest.raises(RuntimeError):
        telegram.poll_once()
    assert not any('UPDATE telegram_poll_offsets' in call.args[0] for call in cur.execute.call_args_list)


def test_disabled_requires_no_database_or_api(monkeypatch):
    monkeypatch.setattr(settings, 'telegram_enabled', False)
    monkeypatch.setattr(telegram, 'get_conn', lambda: pytest.fail('disabled poll reached database'))
    assert not telegram.poll_once() and telegram.start_poller() is None
    response = TestClient(app).get('/channels/telegram/status')
    assert response.status_code == 200 and not response.json()['configured']
    assert 'token' not in response.text.lower()


def test_durable_telegram_pipeline_with_rollback(configured, monkeypatch):
    """Opt-in PostgreSQL test: real SQL/registration, no external calls or commits."""
    import os
    import psycopg
    from psycopg.rows import dict_row
    from app.core.llm import register_mock
    from app.intake.schemas import FollowUp, Extraction, Issue
    if os.environ.get('JANSAHAYAK_DB_TESTS') != '1':
        pytest.skip('Opt-in PostgreSQL test')
    monkeypatch.setattr(settings, 'twilio_enabled', False)
    monkeypatch.setattr(settings, 'llm_provider', 'mock')
    monkeypatch.setattr(settings, 'embeddings_mode', 'fake')
    register_mock(FollowUp, lambda _: FollowUp(complete=True, language='en'))
    register_mock(Extraction, lambda _: Extraction(issues=[Issue(category='road_damage', sub_type='pothole', urgency='normal', summary='Synthetic Telegram pothole complaint', confidence=.99)], language='en', overall_confidence=.99))
    monkeypatch.setattr(service, 'resolve_location', lambda *args: {})
    conn = psycopg.connect(settings.database_url, row_factory=dict_row, connect_timeout=10)
    conn.execute('BEGIN')
    @contextmanager
    def tx():
        with conn.transaction():
            yield conn
    monkeypatch.setattr(telegram, 'get_conn', tx)
    monkeypatch.setattr(worker, 'get_conn', tx)
    pending = []
    sent = []
    def api(method, payload):
        if method == 'getUpdates':
            return list(pending)
        assert method == 'sendMessage'
        sent.append(payload)
        return {'message_id': len(sent)}
    monkeypatch.setattr(telegram, 'api', api)
    try:
        conn.execute("SET LOCAL lock_timeout = '5s'")
        if not conn.execute("SELECT to_regclass('telegram_poll_offsets') AS installed").fetchone()['installed']:
            pytest.skip('Apply Telegram migrations first')
        if conn.execute("SELECT 1 FROM channel_conversations WHERE channel='telegram' AND sender=%s LIMIT 1", (telegram.bot_id(),)).fetchone():
            pytest.skip('Synthetic test bot already has saved conversations')
        conn.execute("DELETE FROM telegram_poll_offsets WHERE bot_id=%s", (telegram.bot_id(),))
        def receive(number, body='', **extra):
            event = update(body, **extra)
            event['update_id'] = number
            pending[:] = [event]
            assert telegram.poll_once()
            # An old Twilio deployment must not consume Telegram inbox/replies.
            assert not conn.execute("SELECT 1 FROM channel_events e JOIN channel_conversations c ON c.id=e.conversation_id WHERE c.channel='telegram' AND e.status='queued'").fetchone()
            assert worker.process_one()
            assert not conn.execute("SELECT 1 FROM channel_outbox o JOIN channel_conversations c ON c.id=o.conversation_id WHERE c.channel='telegram' AND o.status='pending'").fetchone()
            assert worker.deliver_one()
        receive(1, '/english')
        receive(2, 'Synthetic Telegram pothole complaint near public school')
        receive(3, 'AGREE')
        receive(4, '226001, Hazratganj Lucknow')
        receive(5, '1')
        conv = conn.execute("SELECT * FROM channel_conversations WHERE channel='telegram' AND external_key=%s", (f'{telegram.bot_id()}:42',)).fetchone()
        assert conv['state']['stage'] == 'done'
        reference = conv['state']['public_id']
        assert conn.execute('SELECT channel FROM grievances WHERE public_id=%s', (reference,)).fetchone()['channel'] == 'telegram'
        assert reference in sent[-1]['text']
        grievance = conn.execute('SELECT location_resolution, location IS NULL AS unmapped FROM grievances WHERE public_id=%s', (reference,)).fetchone()
        assert grievance['location_resolution']['source'] == 'confirmed_text'
        assert grievance['location_resolution']['source_phrases'] == ['226001, Hazratganj Lucknow']
        assert grievance['unmapped']
        # Redelivery cannot enqueue/register/send a second complaint.
        telegram.poll_once()
        assert not worker.process_one() and not worker.deliver_one()
        assert conn.execute('SELECT count(*) AS n FROM channel_events WHERE conversation_id=%s', (conv['id'],)).fetchone()['n'] == 5
        assert conn.execute('SELECT next_update_id FROM telegram_poll_offsets WHERE bot_id=%s', (telegram.bot_id(),)).fetchone()['next_update_id'] == 6
        # An ambiguous send is held, and is not resent on the next tick.
        def fail_send(*args):
            raise httpx.ReadTimeout('synthetic interruption')
        monkeypatch.setattr(telegram, 'send_message', fail_send)
        receive(6, 'reference')
        assert not worker.deliver_one()
        assert conn.execute("SELECT status FROM channel_outbox WHERE conversation_id=%s ORDER BY created_at DESC, event_id DESC LIMIT 1", (conv['id'],)).fetchone()['status'] == 'unknown'
    finally:
        conn.rollback()
        conn.close()


def test_typed_postal_address_is_confirmed_locally_before_registration(monkeypatch):
    monkeypatch.setattr(service, 'resolve_location', lambda *args: pytest.fail('Explicit postal address should not need an external lookup'))
    monkeypatch.setattr(service.sessions, 'start', lambda *args, **kwargs: pytest.fail('Unconfirmed written address registered'))
    state = {**service.initial_state('en'), 'consented': True, 'stage': 'collect',
             'awaiting_location': True, 'draft': 'Water logging for ten days near Govind Nagar, Kanpur'}
    address = '208002, NawabGanj Kanpur'
    state = service.advance(None, state, 'telegram', {'Body': address})
    assert state['stage'] == 'written_location_choice'
    assert state['written_location']['label'] == address
    assert 'unverified' in state['prompt'] and address in state['prompt']
    assert 'lat' not in state['written_location'] and 'location' not in state
    captured = {}
    monkeypatch.setattr(service.sessions, 'start', lambda conn, **kwargs: captured.update(kwargs) or {
        'done': False, 'session_id': 'session', 'question': 'How deep is the water?'})
    state = service.advance(None, state, 'telegram', {'Body': '1'})
    assert state['stage'] == 'intake'
    assert captured['lat'] is None and captured['lng'] is None
    assert captured['location_resolution'] == {
        'source': 'confirmed_text', 'precision': 'unknown', 'label': address, 'source_phrases': [address]}
    assert captured['input_mode'] == 'telegram'
    monkeypatch.setattr(service.sessions, 'reply', lambda conn, sid, text, **kw: captured.update(kw) or {'done': True, 'public_id': 'JS-WRITTEN', 'departments': ['WATER']})
    state = service.advance(None, state, 'telegram', {'Body': 'Knee deep'})
    assert state['stage'] == 'done' and state['public_id'] == 'JS-WRITTEN'
    assert captured['location_resolution']['source_phrases'] == [address]


def test_unmapped_grounded_address_is_offered_instead_of_repeated_question(monkeypatch):
    address = 'Govind Nagar, Kanpur'
    written = {'source': 'confirmed_text', 'precision': 'unknown', 'label': address, 'source_phrases': [address]}
    monkeypatch.setattr(service, 'resolve_location', lambda *args: {'status': 'unavailable', 'candidates': [], 'written_location': written})
    monkeypatch.setattr(service.sessions, 'start', lambda *args, **kw: pytest.fail('No confirmation yet'))
    state = service.advance(None, {**service.initial_state('en'), 'consented': True}, 'telegram', {'Body': 'Water logging for ten days in ' + address})
    assert state['stage'] == 'written_location_choice' and address in state['prompt']
    state = service.advance(None, state, 'telegram', {'Body': '2'})
    assert state['stage'] == 'collect' and state['awaiting_location']
    state = service.advance(None, state, 'telegram', {'Body': '208002, NawabGanj Kanpur'})
    assert state['written_location']['label'] == '208002, NawabGanj Kanpur'


def test_written_address_can_be_overridden_by_real_pin(monkeypatch):
    written = {'source': 'confirmed_text', 'precision': 'unknown', 'label': 'Govind Nagar, Kanpur', 'source_phrases': ['Govind Nagar, Kanpur']}
    state = service._written_option({**service.initial_state('en'), 'consented': True, 'draft': 'Water logging in Govind Nagar, Kanpur'}, written)
    captured = {}
    monkeypatch.setattr(service.sessions, 'start', lambda conn, **kw: captured.update(kw) or {'done': True, 'public_id': 'JS-PIN', 'departments': []})
    state = service.advance(None, state, 'telegram', {'Latitude': 26.5, 'Longitude': 80.3})
    assert state['stage'] == 'done' and 'written_location' not in state
    assert captured['location_resolution']['source'] == 'user_pin'
    assert captured['lat'] == 26.5


@pytest.mark.parametrize('text', ['208002', 'skip', 'here', 'my house', '123456 987654'])
def test_incomplete_address_is_not_accepted_locally(text):
    assert not service._direct_address(text)


def test_multiple_private_accounts_are_normalized_and_replied_to_independently(configured, monkeypatch):
    # Telegram IDs can exceed 32 bits; both accounts must be accepted unchanged.
    peers = [123456789, 9876543210123]
    requests = []
    monkeypatch.setattr(telegram, 'api', lambda method, payload: requests.append(payload) or {'message_id':len(requests)})
    for peer in peers:
        event = update('/start mobilecheck', chat={'type':'private','id':peer}, **{'from':{'id':peer,'is_bot':False}})
        identity, payload = telegram.normalize(event)
        assert identity == str(peer) and payload['Body'] == 'start'
        telegram.send_message(telegram.bot_id(), identity, 'Consent prompt')
    assert [request['chat_id'] for request in requests] == peers


def test_rejection_diagnostics_do_not_include_message_or_sender():
    event=update('Private complaint text',chat={'type':'group','id':42})
    assert telegram.ignored_reason(event)=='non_private_chat'
    event=update('Private complaint text', **{'from':{'id':43}})
    assert telegram.ignored_reason(event)=='sender_mismatch'
    assert telegram.ignored_reason(update('/start')) is None


def test_two_account_ping_pipeline_in_postgres(configured, monkeypatch):
    """Independent private inboxes and replies, with no real Telegram/AI calls."""
    import os
    import psycopg
    from psycopg.rows import dict_row
    if os.environ.get('JANSAHAYAK_DB_TESTS') != '1':
        pytest.skip('Opt-in PostgreSQL test')
    monkeypatch.setattr(settings,'twilio_enabled',False)
    conn=psycopg.connect(settings.database_url,row_factory=dict_row,connect_timeout=10)
    conn.execute('BEGIN')
    @contextmanager
    def tx():
        with conn.transaction(): yield conn
    monkeypatch.setattr(telegram,'get_conn',tx)
    monkeypatch.setattr(worker,'get_conn',tx)
    peers=[123456789,9876543210123]
    batch=[]
    sent=[]
    for index,peer in enumerate(peers,1):
        event=update('/ping',chat={'type':'private','id':peer},**{'from':{'id':peer,'is_bot':False}})
        event['update_id']=index
        batch.append(event)
    def api(method,payload):
        if method=='getUpdates': return batch
        assert method=='sendMessage'
        sent.append(payload)
        return {'message_id':len(sent)}
    monkeypatch.setattr(telegram,'api',api)
    try:
        if conn.execute("SELECT 1 FROM channel_conversations WHERE channel='telegram' AND sender=%s",(telegram.bot_id(),)).fetchone():
            pytest.skip('Synthetic bot has existing saved conversations')
        conn.execute('DELETE FROM telegram_poll_offsets WHERE bot_id=%s',(telegram.bot_id(),))
        assert telegram.poll_once()
        for _ in peers:
            assert worker.process_one()
            assert worker.deliver_one()
        assert [message['chat_id'] for message in sent]==peers
        assert all('bot is online' in message['text'] for message in sent)
        assert sent[0]['text'] != sent[1]['text']
        assert not worker.process_one() and not worker.deliver_one()
        rows=conn.execute("SELECT peer,state FROM channel_conversations WHERE channel='telegram' AND sender=%s",(telegram.bot_id(),)).fetchall()
        assert {row['peer'] for row in rows}=={str(peer) for peer in peers}
        assert all(row['state']['stage']=='consent' for row in rows)
    finally:
        conn.rollback();conn.close()


def test_delivery_diagnostics_observe_both_accounts_without_content(configured):
    peers=[123456789,9876543210123]
    markers=[]
    for peer in peers:
        event=update('Private complaint and login secret',chat={'type':'private','id':peer},**{'from':{'id':peer,'is_bot':False}})
        metadata=telegram.receipt_metadata(event)
        assert metadata['kind']=='message' and metadata['private_chat']
        assert metadata['ignored_reason'] is None
        assert str(peer) not in str(metadata) and 'Private complaint' not in str(metadata)
        markers.append(metadata['account_check'])
    assert markers[0]!=markers[1]
    unsupported=telegram.receipt_metadata({'update_id':99,'business_message':{'text':'private'}})
    assert unsupported['kind']=='business_message' and unsupported['ignored_reason']=='non_message_update'
