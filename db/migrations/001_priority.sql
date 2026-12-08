-- 001_priority.sql: Deterministic priority scoring, SLA deadlines, and escalations.
-- Idempotent: safe to re-run.

ALTER TABLE tasks ADD COLUMN IF NOT EXISTS priority_score REAL DEFAULT 0;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS sla_due_at TIMESTAMPTZ;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS priority_breakdown JSONB DEFAULT '{}'::jsonb;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS escalation_level INT NOT NULL DEFAULT 0;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS escalated_at TIMESTAMPTZ;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS related_task_id INT REFERENCES tasks(id);

CREATE INDEX IF NOT EXISTS idx_tasks_priority_score ON tasks (priority_score DESC);

CREATE TABLE IF NOT EXISTS escalations (
    id SERIAL PRIMARY KEY,
    task_id INT REFERENCES tasks(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    from_level INT,
    to_level INT,
    from_department TEXT,
    to_department TEXT,
    reason TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
