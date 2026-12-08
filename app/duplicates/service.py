"""Collapse strong duplicate work under the oldest report while retaining every reference."""
from app.core.config import settings
from app.core.db import audit
from app.resolution.service import lock_workflow, cancel_pending
from app.routing.priority import recompute_priority, sla_due


def _merge(conn, source_id, parent_id, actor, reason):
    with conn.cursor() as cur:
        cur.execute("""SELECT t.id, t.grievance_id, t.category, t.department_code, t.status, t.created_at,
                t.urgency, t.duplicate_of_task_id, g.created_at AS report_created_at
            FROM tasks t JOIN grievances g ON g.id=t.grievance_id WHERE t.id=ANY(%s) ORDER BY g.created_at,g.id,t.id""", ([source_id, parent_id],))
        initial = list(cur.fetchall())
        if len(initial) != 2:
            raise LookupError('Source or parent task not found')
        source = next(row for row in initial if row['id']==source_id)
        parent = next(row for row in initial if row['id']==parent_id)
        roots = sorted({row.get('duplicate_of_task_id') or row['id'] for row in initial})
        cur.execute("""SELECT t.id, t.grievance_id, t.category, t.department_code, t.status, t.created_at,
                t.urgency, g.created_at AS report_created_at
            FROM tasks t JOIN grievances g ON g.id=t.grievance_id
            WHERE t.id=ANY(%s) OR t.duplicate_of_task_id=ANY(%s) ORDER BY g.created_at,g.id,t.id""", (roots, roots))
        members = list(cur.fetchall())
    if source['category'] != parent['category'] or source['department_code'] != parent['department_code']:
        raise ValueError('Only the same issue category and responsible department can be merged.')
    if source['grievance_id'] == parent['grievance_id']:
        raise ValueError('Separate work inside one complaint is not a duplicate complaint.')
    if any(row['status']=='closed' for row in members):
        raise ValueError('A new unresolved report cannot be merged into closed work.')
    if len(roots)==1:
        return {'root_task_id': roots[0], 'report_count': len({r['grievance_id'] for r in members}), 'existing': True}
    root = members[0]
    for previous in roots:
        cancel_pending(conn, previous, 'new_duplicate_report_requires_fresh_officer_review', reopen=True)
    with conn.cursor() as cur:
        cur.execute('UPDATE tasks SET duplicate_of_task_id=%s WHERE id=ANY(%s) AND id != %s', (root['id'], [r['id'] for r in members], root['id']))
        cur.execute('UPDATE tasks SET duplicate_of_task_id=NULL WHERE id=%s', (root['id'],))
        urgency = max((r['urgency'] for r in members), key=lambda u:{'low':0,'normal':1,'high':2,'critical':3}.get(u,1))
        deadline = sla_due(root['created_at'], urgency)
        cur.execute('UPDATE tasks SET urgency=%s, sla_due_at=LEAST(COALESCE(sla_due_at,%s),%s) WHERE id=%s', (urgency, deadline, deadline, root['id']))
    reports = len({row['grievance_id'] for row in members})
    for row in members:
        audit(conn, actor, 'duplicate_linked', 'task', str(row['id']), {'parent_task_id':root['id'],'source_task_id':source_id,'report_count':reports,'reason':reason})
        recompute_priority(conn, row['id'])
    return {'root_task_id':root['id'],'report_count':reports,'existing':False}


def merge_duplicate(conn, task_id, parent_task_id, officer, reason):
    if not officer.strip() or not reason.strip():
        raise ValueError('Acting officer and an explicit duplicate-match reason are required.')
    if task_id == parent_task_id:
        raise ValueError('Choose a different complaint as the matching report.')
    from app.intake.masking import mask_pii
    clean, _ = mask_pii(reason)
    lock_workflow(conn)
    return _merge(conn, task_id, parent_task_id, f'officer:{officer.strip()}', clean)


def link_registered_tasks(conn, task_ids):
    if not task_ids:
        return {}
    with conn.cursor() as cur:
        cur.execute("""SELECT t.id, t.grievance_id, t.category, t.department_code FROM tasks t
            JOIN grievances g ON g.id=t.grievance_id
            WHERE t.id=ANY(%s) AND NOT t.needs_review AND t.embedding IS NOT NULL
              AND g.location IS NOT NULL AND COALESCE(g.location_resolution->>'precision','pin') IN ('pin','landmark')""", (task_ids,))
        tasks = list(cur.fetchall())
    if not tasks:
        return {}
    lock_workflow(conn)
    linked = {}
    for task in tasks:
        with conn.cursor() as cur:
            cur.execute("""SELECT p.id, (p.embedding <=> t.embedding) AS distance
                FROM tasks t JOIN grievances g ON g.id=t.grievance_id
                JOIN tasks p ON p.category=t.category AND p.department_code=t.department_code
                JOIN grievances pg ON pg.id=p.grievance_id
                WHERE t.id=%s AND p.grievance_id != t.grievance_id AND p.duplicate_of_task_id IS NULL
                  AND p.status != 'closed' AND p.embedding IS NOT NULL
                  AND pg.location IS NOT NULL AND COALESCE(pg.location_resolution->>'precision','pin') IN ('pin','landmark')
                  AND p.created_at >= t.created_at - (%s * interval '1 day')
                  AND ST_DWithin(g.location,pg.location,%s)
                  AND (p.embedding <=> t.embedding) < %s
                ORDER BY pg.created_at,pg.id,p.id LIMIT 1""",
                (task['id'], settings.cluster_window_days, settings.duplicate_radius_m, settings.duplicate_max_distance))
            parent = cur.fetchone()
        if parent:
            linked[task['id']] = _merge(conn, task['id'], parent['id'], 'system', 'Strong geo-semantic match to the same issue and department; similarity %.4f' % (1-float(parent['distance'])))
    return linked


def duplicate_details(conn, task_ids):
    if not task_ids:return {}
    with conn.cursor() as cur:
        cur.execute("""SELECT t.id AS task_id, t.duplicate_of_task_id,
                root.id AS canonical_task_id, root.grievance_id AS canonical_grievance_id,
                original.public_id AS parent_public_id,
                (SELECT count(DISTINCT peers.grievance_id) FROM tasks peers
                  WHERE peers.id=root.id OR peers.duplicate_of_task_id=root.id)::int AS report_count,
                t.priority_score, t.priority_breakdown, t.urgency, t.sla_due_at
            FROM tasks t JOIN tasks root ON root.id=COALESCE(t.duplicate_of_task_id,t.id)
            JOIN grievances original ON original.id=root.grievance_id WHERE t.id=ANY(%s)""", (task_ids,))
        return {row['task_id']:{**row,'is_duplicate':bool(row['duplicate_of_task_id'])} for row in cur.fetchall()}


def attach_duplicate_details(conn, rows):
    details=duplicate_details(conn,[row['id'] for row in rows])
    for row in rows:
        row.update(details.get(row['id'],{}))
        row.setdefault('is_duplicate',False)
        row.setdefault('report_count',1)
        row.setdefault('canonical_task_id',row['id'])
    return rows
