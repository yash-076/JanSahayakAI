"""Private citizen web sessions and complaint lookup."""
import hmac
from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel, Field
from app.core.config import settings
from app.core.db import get_conn
from app.access.service import digest, issue_session
from app.access.tracking import list_owned, owned_tracking

router = APIRouter()


class LoginCode(BaseModel):
    code: str = Field(min_length=20, max_length=128)


@router.post('/auth/telegram')
def telegram_login(payload: LoginCode):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute('DELETE FROM website_login_codes WHERE token_hash=%s AND expires_at>now() RETURNING bot_id,peer', (digest(payload.code.strip()),))
        actor = cur.fetchone()
        if not actor:
            raise HTTPException(401, 'Invalid or expired code. Send /login to your Telegram bot for a fresh code.')
        return issue_session(conn, {'role':'citizen', **actor})


@router.post('/auth/staff')
def staff_login(payload: LoginCode):
    if not settings.staff_access_key or not hmac.compare_digest(payload.code.encode(), settings.staff_access_key.encode()):
        raise HTTPException(401, 'Invalid staff access key.')
    with get_conn() as conn:
        return issue_session(conn, {'role':'staff'})


@router.get('/auth/session')
def session(request: Request):
    return {'role': request.state.actor['role']}


@router.post('/auth/logout')
def logout(request: Request):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute('DELETE FROM website_sessions WHERE token_hash=%s', (digest(request.headers['authorization'][7:]),))
    return {'signed_out': True}


@router.get('/citizen/complaints')
def complaints(request: Request, page: int = Query(default=1, ge=1, le=100000)):
    if request.state.actor['role'] != 'citizen':
        return []
    with get_conn() as conn:
        return list_owned(conn, request.state.actor, page)


@router.get('/citizen/complaints/{public_id}')
def tracking(public_id: str, request: Request):
    if request.state.actor['role'] != 'citizen':
        raise HTTPException(403, 'Use citizen sign-in to track your complaints.')
    with get_conn() as conn:
        return owned_tracking(conn, request.state.actor, public_id.strip().upper())
