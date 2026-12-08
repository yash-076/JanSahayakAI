-- JanSahayak AI PostgreSQL Schema (PostGIS + pgvector)
-- Idempotent: safe to re-run in Supabase SQL Editor.

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS departments (
    code TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS category_map (
    category TEXT PRIMARY KEY,
    department_code TEXT NOT NULL REFERENCES departments(code)
);

CREATE TABLE IF NOT EXISTS wards (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    code TEXT UNIQUE,
    geom GEOMETRY(MultiPolygon, 4326),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_wards_geom ON wards USING GIST (geom);

CREATE SEQUENCE IF NOT EXISTS grievance_public_seq START 1000;

CREATE TABLE IF NOT EXISTS grievances (
    id SERIAL PRIMARY KEY,
    public_id TEXT UNIQUE NOT NULL,
    raw_text TEXT NOT NULL,
    masked_text TEXT,
    location GEOGRAPHY(Point, 4326),
    location_text TEXT,
    ward_id INTEGER REFERENCES wards(id),
    channel TEXT NOT NULL DEFAULT 'web',
    language TEXT,
    pii_findings JSONB NOT NULL DEFAULT '[]'::jsonb,
    overall_confidence DOUBLE PRECISION,
    status TEXT NOT NULL DEFAULT 'open',
    needs_review BOOLEAN NOT NULL DEFAULT FALSE,
    review_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE grievances ADD COLUMN IF NOT EXISTS location_text TEXT;
ALTER TABLE grievances ADD COLUMN IF NOT EXISTS channel TEXT NOT NULL DEFAULT 'web';
ALTER TABLE grievances ADD COLUMN IF NOT EXISTS language TEXT;
ALTER TABLE grievances ADD COLUMN IF NOT EXISTS pii_findings JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE grievances ADD COLUMN IF NOT EXISTS overall_confidence DOUBLE PRECISION;
ALTER TABLE grievances ADD COLUMN IF NOT EXISTS review_reason TEXT;

CREATE TABLE IF NOT EXISTS clusters (
    id SERIAL PRIMARY KEY,
    title TEXT,
    category TEXT,
    department_code TEXT REFERENCES departments(code),
    ward_id INTEGER REFERENCES wards(id),
    centroid GEOGRAPHY(Point, 4326),
    status TEXT NOT NULL DEFAULT 'open',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS tasks (
    id SERIAL PRIMARY KEY,
    grievance_id INTEGER NOT NULL REFERENCES grievances(id) ON DELETE CASCADE,
    suffix TEXT NOT NULL,
    title TEXT,
    description TEXT,
    category TEXT NOT NULL,
    sub_type TEXT,
    summary TEXT,
    department_code TEXT REFERENCES departments(code),
    urgency TEXT NOT NULL DEFAULT 'normal',
    confidence DOUBLE PRECISION,
    needs_review BOOLEAN NOT NULL DEFAULT FALSE,
    cluster_id INTEGER REFERENCES clusters(id),
    embedding VECTOR(384),
    status TEXT NOT NULL DEFAULT 'open',
    priority_score REAL DEFAULT 0,
    sla_due_at TIMESTAMPTZ,
    priority_breakdown JSONB DEFAULT '{}'::jsonb,
    escalation_level INT NOT NULL DEFAULT 0,
    escalated_at TIMESTAMPTZ,
    related_task_id INT REFERENCES tasks(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (grievance_id, suffix)
);

ALTER TABLE tasks ADD COLUMN IF NOT EXISTS sub_type TEXT;
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS summary TEXT;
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

CREATE TABLE IF NOT EXISTS evidence (
    id SERIAL PRIMARY KEY,
    grievance_id INTEGER REFERENCES grievances(id) ON DELETE CASCADE,
    task_id INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'after',
    file_path TEXT NOT NULL,
    exif_lat DOUBLE PRECISION,
    exif_lon DOUBLE PRECISION,
    exif_timestamp TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE evidence ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'after';

CREATE TABLE IF NOT EXISTS verifications (
    id SERIAL PRIMARY KEY,
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    officer_id TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    outcome TEXT,
    signals JSONB NOT NULL DEFAULT '{}'::jsonb,
    reasons JSONB NOT NULL DEFAULT '[]'::jsonb,
    citizen_resolved BOOLEAN,
    flags JSONB NOT NULL DEFAULT '{}'::jsonb,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE verifications ADD COLUMN IF NOT EXISTS outcome TEXT;
ALTER TABLE verifications ADD COLUMN IF NOT EXISTS signals JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE verifications ADD COLUMN IF NOT EXISTS reasons JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE verifications ADD COLUMN IF NOT EXISTS citizen_resolved BOOLEAN;

CREATE TABLE IF NOT EXISTS repairs (
    id SERIAL PRIMARY KEY,
    task_id INTEGER REFERENCES tasks(id) ON DELETE CASCADE,
    cluster_id INTEGER REFERENCES clusters(id),
    department_code TEXT REFERENCES departments(code),
    asset_ref TEXT,
    category TEXT,
    location GEOGRAPHY(Point, 4326),
    repaired_at TIMESTAMPTZ,
    status TEXT NOT NULL DEFAULT 'scheduled',
    notes TEXT,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE repairs ALTER COLUMN task_id DROP NOT NULL;
ALTER TABLE repairs ADD COLUMN IF NOT EXISTS asset_ref TEXT;
ALTER TABLE repairs ADD COLUMN IF NOT EXISTS category TEXT;
ALTER TABLE repairs ADD COLUMN IF NOT EXISTS location GEOGRAPHY(Point, 4326);
ALTER TABLE repairs ADD COLUMN IF NOT EXISTS repaired_at TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS root_cause_alerts (
    id SERIAL PRIMARY KEY,
    ward_id INTEGER REFERENCES wards(id),
    category TEXT,
    cluster_id INTEGER REFERENCES clusters(id),
    asset_ref TEXT,
    score DOUBLE PRECISION DEFAULT 0,
    summary TEXT NOT NULL,
    hypothesis TEXT,
    recommendation TEXT,
    caveats TEXT,
    confidence DOUBLE PRECISION,
    location GEOGRAPHY(Point, 4326),
    evidence_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'open',
    decided_by TEXT,
    decision_note TEXT,
    decided_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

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

CREATE TABLE IF NOT EXISTS audit_log (
    id BIGSERIAL PRIMARY KEY,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    detail JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS intake_sessions (
    id UUID PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'active',
    turn_count INTEGER NOT NULL DEFAULT 0,
    turns JSONB NOT NULL DEFAULT '[]'::jsonb,
    accumulated_masked TEXT NOT NULL DEFAULT '',
    accumulated_raw TEXT NOT NULL DEFAULT '',
    lat DOUBLE PRECISION,
    lng DOUBLE PRECISION,
    language TEXT,
    input_mode TEXT NOT NULL DEFAULT 'text',
    public_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

ALTER TABLE intake_sessions ADD COLUMN IF NOT EXISTS input_mode TEXT NOT NULL DEFAULT 'text';
ALTER TABLE intake_sessions ADD COLUMN IF NOT EXISTS public_id TEXT;

-- Seed departments
INSERT INTO departments (code, name) VALUES
    ('PWD', 'Public Works'),
    ('MC', 'Municipal Corporation'),
    ('ELEC', 'Electricity Department'),
    ('WATER', 'Water Board')
ON CONFLICT (code) DO NOTHING;

-- Seed category_map
INSERT INTO category_map (category, department_code) VALUES
    ('pothole', 'PWD'),
    ('road_damage', 'PWD'),
    ('drain_blockage', 'MC'),
    ('garbage', 'MC'),
    ('sewage', 'MC'),
    ('streetlight', 'ELEC'),
    ('power_fault', 'ELEC'),
    ('water_supply', 'WATER'),
    ('water_leak', 'WATER'),
    ('flooding', 'WATER')
ON CONFLICT (category) DO NOTHING;
