ALTER TABLE grievances ADD COLUMN IF NOT EXISTS location_resolution JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE intake_sessions ADD COLUMN IF NOT EXISTS location_resolution JSONB NOT NULL DEFAULT '{}'::jsonb;
