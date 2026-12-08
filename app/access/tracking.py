"""Citizen-safe tracking responses: no other reporters, references or audit payloads."""
import copy
import re
import hashlib
import hmac
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from app.access.service import check_owner, issue_login_code
from app.core.config import settings


def account_marker(sender, peer):
    # A diagnostic label, never a login credential or a raw Telegram identifier.
    return hmac.new(settings.telegram_bot_token.encode(), f'{sender}:{peer}'.encode(), hashlib.sha256).hexdigest()[:10]


def list_owned(conn, actor, page=1):
    with conn.cursor() as cur:
        cur.execute('''SELECT g.public_id,g.status,g.created_at,g.updated_at,g.location_text,
            left(g.masked_text,180) AS summary FROM complaint_owners o
            JOIN grievances g ON g.id=o.grievance_id
            WHERE o.bot_id=%s AND o.peer=%s ORDER BY g.created_at DESC,g.id DESC
            LIMIT 10 OFFSET %s''', (actor['bot_id'],actor['peer'],(page-1)*10))
        return list(cur.fetchall())


def owned_tracking(conn, actor, public_id):
    from app.intelligence.service import task_estimate
    from app.resolution.service import resolution_status
    check_owner(conn, actor, public_id=public_id)
    with conn.cursor() as cur:
        cur.execute('''SELECT id,public_id,status,masked_text,location_text,channel,language,
            needs_review,created_at,updated_at,location_resolution,
            ST_Y(location::geometry) AS lat,ST_X(location::geometry) AS lng
            FROM grievances WHERE public_id=%s''', (public_id,))
        complaint = dict(cur.fetchone())
        cur.execute('''SELECT id,suffix,category,summary,department_code AS department,
            urgency,status,sla_due_at,escalation_level,updated_at,resolved_at
            FROM tasks WHERE grievance_id=%s ORDER BY id''', (complaint['id'],))
        tasks = [dict(row) for row in cur.fetchall()]
        complaint['tasks'] = tasks
        cur.execute('''SELECT id,action,created_at,'system' AS actor,'grievance' AS entity,
            '{}'::jsonb AS detail FROM audit_log
            WHERE (entity='grievance' AND entity_id=%s)
            OR (entity='task' AND entity_id=ANY(%s))
            ORDER BY created_at,id LIMIT 100''', (public_id,[str(t['id']) for t in tasks]))
        timeline = list(cur.fetchall())
    estimates, resolutions = {}, {}
    for task in tasks:
        estimates[task['id']] = task_estimate(conn,task['id'])
        status = resolution_status(conn,task['id'])
        req = status.get('request')
        resolutions[task['id']] = {
            'task_id':task['id'], 'task_status':task['status'], 'can_confirm':status['can_confirm'],
            'citizen_response':status.get('citizen_response'),
            'request':{key:req.get(key) for key in ('status','opened_at','due_at')} if req else None}
    return {'complaint':complaint,'timeline':timeline,'estimates':estimates,'resolutions':resolutions}


def bot_command(conn, conv, payload):
    text = str(payload.get('Body') or '').strip()
    parts = text.split()
    command = parts[0].split('@',1)[0].lstrip('/').lower() if parts else ''
    if command not in {'mycomplaints','complaints','track','status','login','ping'}:
        return None
    actor = {'role':'citizen','bot_id':conv['sender'],'peer':conv['peer']}
    state = copy.deepcopy(conv['state'])
    if command == 'ping':
        state['prompt'] = ('JanSahayak bot is online.\nAccount check: ' + account_marker(conv['sender'],conv['peer'])
            + '\nMatching codes on two devices mean the same Telegram account. Different codes mean different accounts, with separate complaint lists.\nThis is a diagnostic code, not a sign-in code. Use /help for commands.')
        return state
    if command == 'login':
        code = issue_login_code(conn,actor)
        state['prompt'] = f'Website sign-in code (valid 5 minutes, one use):\n{code}\nPaste it in the citizen website sign-in form. Never share this code. /mycomplaints lists your complaints.'
        return state
    if command in {'mycomplaints','complaints'} or (command == 'status' and len(parts)==1):
        if len(parts)>2 or (len(parts)==2 and (not parts[1].isdigit() or not 1<=int(parts[1])<=100000)):
            state['prompt']='Use /mycomplaints or /mycomplaints 2 for the next page.'
            return state
        page=int(parts[1]) if len(parts)==2 else 1
        rows=list_owned(conn,actor,page)
        state['prompt']='Your complaints:\n'+'\n'.join(f"{r['public_id']} · {r['status']} · {str(r['created_at'])[:10]}" for r in rows) if rows else 'No complaints found on this page in your account.'
        if rows:
            state['prompt']+=f"\nTo track your complaint, send /track {rows[0]['public_id']}"
        if len(rows)==10:
            state['prompt']+=f'\n/mycomplaints {page+1} shows the next page.'
        elif page>1:
            state['prompt']+=f'\n/mycomplaints {page-1} shows the previous page.'
        return state
    if len(parts)!=2 or not re.fullmatch(r'JS-\d{1,20}',parts[1].upper()):
        state['prompt']='Send /track followed by your complaint reference. /mycomplaints lists your own references.'
        return state
    try:
        data=owned_tracking(conn,actor,parts[1].upper())
    except HTTPException as exc:
        if exc.status_code!=404:
            raise
        state['prompt']='Complaint not found in your account. Use /mycomplaints to see your own references.'
        return state
    g=data['complaint']
    lines=[f"{g['public_id']} · {g['status']}",f"Updated: {g['updated_at'].astimezone(ZoneInfo('Asia/Kolkata')).strftime('%d %b %Y %H:%M IST')}"]
    for task in g['tasks']:
        due=task['sla_due_at']
        lines.append(f"{task['department']} · {task['status']}"+(f" · service target: {due.astimezone(ZoneInfo('Asia/Kolkata')).strftime('%d %b %Y IST')}" if due else ''))
    lines.append('Updates are visible only to the Telegram account that raised the complaint. /login lets you view it on the website.')
    state['prompt']='\n'.join(lines)[:1500]
    return state
