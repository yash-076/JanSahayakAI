-- 003_rootcause.sql: Recurrence detection on repairs and root-cause alerts.
-- Idempotent: safe to re-run.

ALTER TABLE repairs ALTER COLUMN task_id DROP NOT NULL;
ALTER TABLE repairs ADD COLUMN IF NOT EXISTS asset_ref TEXT;
ALTER TABLE repairs ADD COLUMN IF NOT EXISTS category TEXT;
ALTER TABLE repairs ADD COLUMN IF NOT EXISTS location GEOGRAPHY(Point, 4326);
ALTER TABLE repairs ADD COLUMN IF NOT EXISTS repaired_at TIMESTAMPTZ;

ALTER TABLE root_cause_alerts ADD COLUMN IF NOT EXISTS asset_ref TEXT;
ALTER TABLE root_cause_alerts ADD COLUMN IF NOT EXISTS score DOUBLE PRECISION DEFAULT 0;
ALTER TABLE root_cause_alerts ADD COLUMN IF NOT EXISTS hypothesis TEXT;
ALTER TABLE root_cause_alerts ADD COLUMN IF NOT EXISTS recommendation TEXT;
ALTER TABLE root_cause_alerts ADD COLUMN IF NOT EXISTS caveats TEXT;
ALTER TABLE root_cause_alerts ADD COLUMN IF NOT EXISTS location GEOGRAPHY(Point, 4326);
ALTER TABLE root_cause_alerts ADD COLUMN IF NOT EXISTS evidence_summary JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE root_cause_alerts ADD COLUMN IF NOT EXISTS decided_by TEXT;
ALTER TABLE root_cause_alerts ADD COLUMN IF NOT EXISTS decision_note TEXT;
ALTER TABLE root_cause_alerts ADD COLUMN IF NOT EXISTS decided_at TIMESTAMPTZ;

CREATE UNIQUE INDEX IF NOT EXISTS idx_root_cause_asset_cat
    ON root_cause_alerts (asset_ref, category)
    WHERE asset_ref IS NOT NULL;
