-- Related clusters remain suggestions; strong/confirmed duplicates have an explicit parent.
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS duplicate_of_task_id INT REFERENCES tasks(id);
CREATE INDEX IF NOT EXISTS idx_tasks_duplicate_parent ON tasks(duplicate_of_task_id);
CREATE TABLE IF NOT EXISTS resolution_requests (
    id BIGSERIAL PRIMARY KEY,
    root_task_id INT NOT NULL REFERENCES tasks(id),
    officer TEXT NOT NULL,
    note TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','confirmed','auto_closed','rejected','cancelled')),
    opened_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    due_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '48 hours',
    closed_at TIMESTAMPTZ,
    closure_reason TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_resolution_one_pending ON resolution_requests(root_task_id) WHERE status='pending';
CREATE INDEX IF NOT EXISTS idx_resolution_due ON resolution_requests(due_at) WHERE status='pending';
CREATE TABLE IF NOT EXISTS resolution_votes (
    resolution_id BIGINT NOT NULL REFERENCES resolution_requests(id),
    task_id INT NOT NULL REFERENCES tasks(id),
    resolved BOOLEAN NOT NULL,
    responded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY(resolution_id, task_id)
);
CREATE TABLE IF NOT EXISTS resolution_worker_health (
    name TEXT PRIMARY KEY,
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
