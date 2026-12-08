-- Durable 45-day RCA windows, findings and higher-authority inspections.
CREATE TABLE IF NOT EXISTS rca_runs (
    id BIGSERIAL PRIMARY KEY,
    trigger TEXT NOT NULL CHECK(trigger IN ('scheduled','manual')),
    status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','completed','failed')),
    window_start TIMESTAMPTZ NOT NULL,
    window_end TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ, completed_at TIMESTAMPTZ, lease_until TIMESTAMPTZ,
    summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_code TEXT,
    CHECK(window_start < window_end)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_rca_active ON rca_runs ((1)) WHERE status IN ('queued','running');
CREATE TABLE IF NOT EXISTS rca_schedule (
    id INT PRIMARY KEY CHECK(id=1),
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    next_due_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    retry_after TIMESTAMPTZ,
    last_completed_run_id BIGINT REFERENCES rca_runs(id),
    worker_seen_at TIMESTAMPTZ
);
INSERT INTO rca_schedule(id) VALUES (1) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS rca_findings (
    id BIGSERIAL PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES rca_runs(id),
    department_code TEXT NOT NULL,
    location GEOGRAPHY(Point,4326) NOT NULL,
    radius_m DOUBLE PRECISION NOT NULL CHECK(radius_m > 0),
    priority_score DOUBLE PRECISION NOT NULL,
    report_count INT NOT NULL,
    facts JSONB NOT NULL,
    hypothesis JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_rca_finding_geo ON rca_findings USING gist(location);
CREATE INDEX IF NOT EXISTS idx_rca_finding_run ON rca_findings(run_id);
CREATE TABLE IF NOT EXISTS rca_inspections (
    id BIGSERIAL PRIMARY KEY,
    finding_id BIGINT NOT NULL UNIQUE REFERENCES rca_findings(id),
    department_code TEXT NOT NULL,
    location GEOGRAPHY(Point,4326) NOT NULL,
    authority_level INT NOT NULL DEFAULT 2 CHECK(authority_level IN (1,2,3)),
    status TEXT NOT NULL DEFAULT 'requested' CHECK(status IN ('requested','scheduled','completed','dismissed')),
    reason TEXT NOT NULL,
    officer TEXT, note TEXT, scheduled_for TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_rca_inspection_geo ON rca_inspections USING gist(location);
CREATE TABLE IF NOT EXISTS rca_finding_inspections (
    finding_id BIGINT PRIMARY KEY REFERENCES rca_findings(id),
    inspection_id BIGINT NOT NULL REFERENCES rca_inspections(id)
);
CREATE INDEX IF NOT EXISTS idx_grievances_created ON grievances(created_at);
