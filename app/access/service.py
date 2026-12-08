"""Server-side ownership: Telegram identity, short-lived login codes and sessions."""
from contextvars import ContextVar
import hashlib
import secrets

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.db import get_conn

identity = ContextVar('citizen_identity', default=None)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def own_complaint(conn, grievance_id):
    actor = identity.get()
    if actor and actor['role'] == 'citizen':
        with conn.cursor() as cur:
            cur.execute('INSERT INTO complaint_owners(grievance_id,bot_id,peer) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING',
                        (grievance_id, actor['bot_id'], actor['peer']))


def own_intake(conn, session_id):
    actor = identity.get()
    if actor and actor['role'] == 'citizen':
        with conn.cursor() as cur:
            cur.execute('INSERT INTO intake_owners(session_id,bot_id,peer) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING',
                        (session_id, actor['bot_id'], actor['peer']))


def check_owner(conn, actor, *, public_id=None, task_id=None, session_id=None):
    with conn.cursor() as cur:
        if public_id is not None:
            cur.execute('SELECT 1 FROM complaint_owners o JOIN grievances g ON g.id=o.grievance_id WHERE o.bot_id=%s AND o.peer=%s AND g.public_id=%s', (actor['bot_id'], actor['peer'], public_id))
        elif task_id is not None:
            cur.execute('SELECT 1 FROM complaint_owners o JOIN tasks t ON t.grievance_id=o.grievance_id WHERE o.bot_id=%s AND o.peer=%s AND t.id=%s', (actor['bot_id'], actor['peer'], task_id))
        else:
            cur.execute('SELECT 1 FROM intake_owners WHERE bot_id=%s AND peer=%s AND session_id::text=%s', (actor['bot_id'], actor['peer'], session_id))
        if not cur.fetchone():
            raise HTTPException(404, 'Complaint or draft not found in your account.')


def issue_login_code(conn, actor):
    code = secrets.token_urlsafe(24)
    with conn.cursor() as cur:
        cur.execute('DELETE FROM website_login_codes WHERE (bot_id=%s AND peer=%s) OR expires_at < now()', (actor['bot_id'], actor['peer']))
        cur.execute('INSERT INTO website_login_codes(token_hash,bot_id,peer) VALUES (%s,%s,%s)', (digest(code), actor['bot_id'], actor['peer']))
    return code


def issue_session(conn, actor):
    token = secrets.token_urlsafe(32)
    with conn.cursor() as cur:
        cur.execute('DELETE FROM website_sessions WHERE expires_at < now()')
        cur.execute('INSERT INTO website_sessions(token_hash,role,bot_id,peer) VALUES (%s,%s,%s,%s)', (digest(token), actor['role'], actor.get('bot_id'), actor.get('peer')))
    return {'token': token, 'role': actor['role']}


def authenticate(request):
    header = request.headers.get('authorization', '')
    if not header.startswith('Bearer ') or len(header) > 200:
        raise HTTPException(401, 'Sign in to continue.')
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute('SELECT role,bot_id,peer FROM website_sessions WHERE token_hash=%s AND expires_at>now()', (digest(header[7:]),))
        actor = cur.fetchone()
    if not actor:
        raise HTTPException(401, 'Your session expired. Sign in again.')
    return dict(actor)


def check_request_owner(actor, **resource):
    with get_conn() as conn:
        check_owner(conn, actor, **resource)


PUBLIC = {'/health', '/health/db', '/catalog', '/channels/telegram/status', '/auth/telegram', '/auth/staff'}
CITIZEN_CREATE = {'/intake/start', '/intake/start-audio', '/grievance', '/grievance/audio', '/location/resolve', '/intake/photo/analyze', '/speech/transcribe', '/speech/synthesize'}


async def authorize_request(request: Request):
    """Deny by default; all old broad data APIs are staff-only."""
    path = request.scope['route'].path
    if path in PUBLIC or path.startswith('/webhooks/twilio/'):
        yield
        return
    actor = await run_in_threadpool(authenticate, request)
    request.state.actor = actor
    token = identity.set(actor)
    try:
        if actor['role'] != 'staff':
            allowed = path.startswith('/citizen/') or path in {'/auth/session', '/auth/logout'}
            allowed = allowed or (request.method == 'POST' and path in CITIZEN_CREATE)
            if path.startswith('/intake/{session_id}'):
                await run_in_threadpool(check_request_owner, actor, session_id=request.path_params['session_id'])
                allowed = True
            if request.method == 'POST' and path in {'/tasks/{task_id}/citizen-confirm', '/tasks/{task_id}/evidence'}:
                await run_in_threadpool(check_request_owner, actor, task_id=request.path_params['task_id'])
                allowed = True
            if not allowed:
                raise HTTPException(403, 'Staff sign-in required for this operation.')
        yield
    finally:
        identity.reset(token)
