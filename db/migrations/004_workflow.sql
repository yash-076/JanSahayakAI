-- Additive workflow fields; no complaint data is removed.
ALTER TABLE grievances ADD COLUMN IF NOT EXISTS district TEXT;
ALTER TABLE intake_sessions ADD COLUMN IF NOT EXISTS district TEXT;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS assigned_to TEXT;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ;

CREATE OR REPLACE FUNCTION track_task_status() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at := now();
    IF NEW.status = 'closed' AND OLD.status != 'closed' THEN
        NEW.resolved_at := now();
    ELSIF NEW.status != 'closed' THEN
        NEW.resolved_at := NULL;
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS task_status_timestamps ON tasks;
CREATE TRIGGER task_status_timestamps BEFORE UPDATE ON tasks
FOR EACH ROW EXECUTE FUNCTION track_task_status();

CREATE OR REPLACE FUNCTION synchronize_complaint_status() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE grievances SET status = CASE
        WHEN NOT EXISTS (SELECT 1 FROM tasks WHERE grievance_id = NEW.grievance_id AND status != 'closed') THEN 'closed'
        WHEN EXISTS (SELECT 1 FROM tasks WHERE grievance_id = NEW.grievance_id AND status = 'reopened') THEN 'reopened'
        ELSE 'open' END, updated_at = now()
    WHERE id = NEW.grievance_id;
    IF NEW.cluster_id IS NOT NULL THEN
        UPDATE clusters SET status = CASE
            WHEN NOT EXISTS (SELECT 1 FROM tasks WHERE cluster_id = NEW.cluster_id AND status != 'closed') THEN 'closed'
            WHEN status = 'closed' THEN 'in_progress'
            ELSE status END
        WHERE id = NEW.cluster_id;
    END IF;
    RETURN NULL;
END;
$$;
DROP TRIGGER IF EXISTS complaint_status_sync ON tasks;
CREATE TRIGGER complaint_status_sync AFTER UPDATE OF status ON tasks
FOR EACH ROW EXECUTE FUNCTION synchronize_complaint_status();

INSERT INTO departments (code, name) VALUES ('WCD', 'Women & Child Development')
ON CONFLICT (code) DO NOTHING;
INSERT INTO category_map (category, department_code) VALUES
    ('public_building', 'PWD'), ('anganwadi', 'WCD')
ON CONFLICT (category) DO NOTHING;

-- Existing demo wards are explicitly Kanpur; other records remain unassigned.
UPDATE grievances g SET district = 'Kanpur Nagar'
FROM wards w WHERE g.ward_id = w.id AND w.code LIKE 'KNP-%' AND g.district IS NULL;
CREATE INDEX IF NOT EXISTS idx_grievances_district ON grievances(district);

CREATE TABLE IF NOT EXISTS quality_runs (
    id BIGSERIAL PRIMARY KEY,
    dialect TEXT NOT NULL,
    sample_count INT NOT NULL,
    metrics JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
