ALTER TABLE tasks ADD COLUMN IF NOT EXISTS routing_reason TEXT;
CREATE INDEX IF NOT EXISTS idx_tasks_related_department ON tasks(related_task_id, department_code);
