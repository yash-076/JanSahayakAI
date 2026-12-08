"""Officer approval plus citizen confirmation, explicit disputes and a 48-hour deadline."""
from datetime import datetime, timezone

from app.core.db import audit
from app.intake.masking import mask_pii

# Shared transaction lock serializes duplicate membership and resolution decisions.
# No AI/network-provider calls are made while holding it.
WORKFLOW_LOCK = 69452026


def lock_workflow(conn):
    with conn.cursor() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(%s)', (WORKFLOW_LOCK,))


def group(conn, task_id):
    with conn.cursor() as cur:
        cur.execute('SELECT id, grievance_id, urgency, status, duplicate_of_task_id FROM tasks WHERE id = %s', (task_id,))
        task = cur.fetchone()
        if not task:
            raise LookupError('Task not found')
        root_id = task.get('duplicate_of_task_id') or task['id']
        cur.execute('SELECT id, grievance_id, status FROM tasks WHERE id = %s OR duplicate_of_task_id = %s ORDER BY id', (root_id, root_id))
        members = list(cur.fetchall())
        return task, root_id, members or [task]


def latest_request(conn, root_id):
    with conn.cursor() as cur:
        cur.execute('SELECT * FROM resolution_requests WHERE root_task_id = %s ORDER BY id DESC LIMIT 1 FOR UPDATE', (root_id,))
        return cur.fetchone()


def _set_group(conn, members, status):
    with conn.cursor() as cur:
        cur.execute("""UPDATE tasks SET status = %s,
            needs_review = CASE WHEN %s = 'reopened' THEN TRUE WHEN %s = 'closed' THEN FALSE ELSE needs_review END,
            escalation_level = CASE WHEN %s = 'reopened' THEN GREATEST(escalation_level, 1) ELSE escalation_level END
            WHERE id = ANY(%s)""", (status, status, status, status, [item['id'] for item in members]))


def resolution_status(conn, task_id):
    task, root_id, members = group(conn, task_id)
    with conn.cursor() as cur:
        cur.execute('SELECT public_id FROM grievances WHERE id = (SELECT grievance_id FROM tasks WHERE id = %s)', (root_id,))
        parent = cur.fetchone()
        cur.execute('SELECT * FROM resolution_requests WHERE root_task_id = %s ORDER BY id DESC LIMIT 1', (root_id,))
        request = cur.fetchone()
        vote = None
        if request:
            cur.execute('SELECT resolved, responded_at FROM resolution_votes WHERE resolution_id = %s AND task_id = %s', (request['id'], task_id))
            vote = cur.fetchone()
    return {'task_id': task_id, 'root_task_id': root_id, 'is_duplicate': task_id != root_id,
            'parent_public_id': parent['public_id'] if parent else None,
            'report_count': len({member['grievance_id'] for member in members}),
            'request': request, 'citizen_response': vote,
            'can_confirm': bool(request and request['status'] == 'pending'),
            'task_status': task['status']}


def mark_officer_resolved(conn, task_id, officer, note):
    if not officer.strip() or not note.strip():
        raise ValueError('Acting officer and a resolution note are required')
    lock_workflow(conn)
    task, root_id, members = group(conn, task_id)
    if root_id != task_id:
        raise ValueError(f'This is a duplicate. Mark the parent task {root_id} resolved instead.')
    if task['status'] == 'closed':
        raise ValueError('Closed work must first be reopened by a citizen dispute.')
    request = latest_request(conn, root_id)
    if request and request['status'] == 'pending':
        return {'task_id': root_id, 'resolution': request, 'existing': True}
    clean_note, _ = mask_pii(note.strip())
    with conn.cursor() as cur:
        cur.execute('INSERT INTO resolution_requests(root_task_id, officer, note) VALUES (%s, %s, %s) RETURNING *', (root_id, officer.strip(), clean_note))
        request = cur.fetchone()
    _set_group(conn, members, 'awaiting_verification')
    for member in members:
        audit(conn, f'officer:{officer.strip()}', 'resolution_requested', 'task', str(member['id']),
              {'parent_task_id': root_id, 'resolution_id': request['id'], 'note': clean_note,
               'due_at': request['due_at'].isoformat(), 'report_count': len(members)})
    return {'task_id': root_id, 'resolution': request, 'existing': False}


def cancel_pending(conn, task_id, reason, reopen=False):
    """Progress changes and fresh reports invalidate a previous officer approval."""
    lock_workflow(conn)
    _, root_id, members = group(conn, task_id)
    request = latest_request(conn, root_id)
    if request and request['status'] == 'pending':
        with conn.cursor() as cur:
            cur.execute("UPDATE resolution_requests SET status = 'cancelled', closed_at = now(), closure_reason = %s WHERE id = %s", (reason, request['id']))
        if reopen:
            _set_group(conn, members, 'reopened')
        audit(conn, 'system', 'resolution_cancelled', 'task', str(root_id), {'resolution_id': request['id'], 'reason': reason})


def _close(conn, root_id, members, request, automatic=False):
    reason = 'officer_approved_no_response_48h' if automatic else 'officer_and_parent_citizen_agreed'
    with conn.cursor() as cur:
        cur.execute("UPDATE resolution_requests SET status = %s, closed_at = now(), closure_reason = %s WHERE id = %s", ('auto_closed' if automatic else 'confirmed', reason, request['id']))
    _set_group(conn, members, 'closed')
    for member in members:
        audit(conn, 'system', 'resolution_auto_closed' if automatic else 'resolution_confirmed', 'task', str(member['id']),
              {'resolution_id': request['id'], 'parent_task_id': root_id, 'reason': reason})
    return {'outcome': 'approve', 'reasons': [reason], 'parent_task_id': root_id, 'closed_tasks': [item['id'] for item in members]}


def approval_is_current(request, members, votes):
    """A human approval survives only while every linked issue is awaiting a reply."""
    return bool(request and request['status'] == 'pending' and members
                and all(member['status'] == 'awaiting_verification' for member in members)
                and not any(not vote['resolved'] for vote in votes))


def record_citizen_response(conn, task_id, resolved):
    lock_workflow(conn)
    task, root_id, members = group(conn, task_id)
    request = latest_request(conn, root_id)
    if not resolved:
        if request:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO resolution_votes(resolution_id, task_id, resolved) VALUES (%s, %s, FALSE) ON CONFLICT(resolution_id, task_id) DO UPDATE SET resolved=FALSE, responded_at=now()", (request['id'], task_id))
                cur.execute("UPDATE resolution_requests SET status = 'rejected', closed_at = now(), closure_reason = 'citizen_disputed' WHERE id = %s", (request['id'],))
        _set_group(conn, members, 'reopened')
        for member in members:
            audit(conn, 'citizen', 'resolution_disputed', 'task', str(member['id']), {'reported_task_id': task_id, 'parent_task_id': root_id})
        return {'outcome': 'reopen', 'reasons': ['Citizen reported that the problem is unresolved'], 'parent_task_id': root_id}
    if not request or request['status'] in {'rejected', 'cancelled'}:
        return {'outcome': 'review', 'reasons': ['An officer must mark the parent work resolved before citizen confirmation.'], 'parent_task_id': root_id}
    if request['status'] in {'confirmed', 'auto_closed'}:
        return {'outcome': 'approve', 'reasons': [request['closure_reason']], 'parent_task_id': root_id}
    with conn.cursor() as cur:
        cur.execute("INSERT INTO resolution_votes(resolution_id, task_id, resolved) VALUES (%s, %s, TRUE) ON CONFLICT(resolution_id, task_id) DO UPDATE SET resolved=TRUE, responded_at=now()", (request['id'], task_id))
        cur.execute('SELECT task_id, resolved FROM resolution_votes WHERE resolution_id = %s', (request['id'],))
        votes = list(cur.fetchall())
    audit(conn, 'citizen', 'resolution_response', 'task', str(task_id), {'resolution_id': request['id'], 'resolved': True})
    if not approval_is_current(request, members, votes):
        cancel_pending(conn, root_id, 'approval_invalidated', reopen=True)
        return {'outcome': 'review', 'reasons': ['Work changed after officer approval. A fresh officer resolution is required.'], 'parent_task_id': root_id}
    if task_id == root_id and not any(not vote['resolved'] for vote in votes):
        return _close(conn, root_id, members, request)
    return {'outcome': 'review', 'reasons': ['Your confirmation is recorded. Awaiting the original reporter or the 48-hour deadline.'], 'parent_task_id': root_id}


def close_due(conn, now=None, limit=100):
    """Only unanswered, still-approved work can close at its server-generated deadline."""
    ref = now or datetime.now(timezone.utc)
    lock_workflow(conn)
    with conn.cursor() as cur:
        cur.execute("SELECT root_task_id FROM resolution_requests WHERE status = 'pending' AND due_at <= %s ORDER BY due_at LIMIT %s", (ref, limit))
        due = list(cur.fetchall())
    closed = []
    for row in due:
        task, root_id, members = group(conn, row['root_task_id'])
        request = latest_request(conn, root_id)
        if not request or request['status'] != 'pending' or request['due_at'] > ref:
            continue
        with conn.cursor() as cur:
            cur.execute('SELECT resolved FROM resolution_votes WHERE resolution_id = %s', (request['id'],))
            votes = list(cur.fetchall())
        if not approval_is_current(request, members, votes):
            cancel_pending(conn, root_id, 'approval_invalidated', reopen=True)
            continue
        _close(conn, root_id, members, request, automatic=True)
        closed.append(root_id)
    return {'closed_groups': len(closed), 'task_ids': closed}
