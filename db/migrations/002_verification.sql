-- 002_verification.sql: Adaptive pre-closure verification columns.
-- Idempotent: safe to re-run.

ALTER TABLE evidence ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'after';

ALTER TABLE verifications ADD COLUMN IF NOT EXISTS outcome TEXT;
ALTER TABLE verifications ADD COLUMN IF NOT EXISTS signals JSONB NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE verifications ADD COLUMN IF NOT EXISTS reasons JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE verifications ADD COLUMN IF NOT EXISTS citizen_resolved BOOLEAN;
