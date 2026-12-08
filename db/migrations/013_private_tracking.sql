-- Ownership is independent of mutable conversation drafts and complaint references.
CREATE TABLE IF NOT EXISTS complaint_owners (
    grievance_id INTEGER PRIMARY KEY REFERENCES grievances(id),
    bot_id TEXT NOT NULL,
    peer TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_complaint_owners_identity ON complaint_owners(bot_id, peer, grievance_id);
CREATE TABLE IF NOT EXISTS intake_owners (
    session_id UUID PRIMARY KEY REFERENCES intake_sessions(id),
    bot_id TEXT NOT NULL,
    peer TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS website_login_codes (
    token_hash TEXT PRIMARY KEY,
    bot_id TEXT NOT NULL,
    peer TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '5 minutes'
);
CREATE TABLE IF NOT EXISTS website_sessions (
    token_hash TEXT PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('citizen', 'staff')),
    bot_id TEXT,
    peer TEXT,
    expires_at TIMESTAMPTZ NOT NULL DEFAULT now() + interval '24 hours',
    CHECK (role <> 'citizen' OR (bot_id IS NOT NULL AND peer IS NOT NULL))
);
-- Recover proven Telegram ownership from transactional processing audit records,
-- including complaints from before NEW reset the conversation's current draft.
INSERT INTO complaint_owners(grievance_id, bot_id, peer)
SELECT DISTINCT ON (g.id) g.id,c.sender,c.peer
FROM audit_log a JOIN channel_events e ON e.id::text = a.detail->>'event_id'
JOIN channel_conversations c ON c.id=e.conversation_id
JOIN grievances g ON g.public_id=a.detail->>'public_id'
WHERE a.action='channel_processed' AND c.channel='telegram' AND g.channel='telegram'
ORDER BY g.id,a.id
ON CONFLICT(grievance_id) DO NOTHING;
INSERT INTO complaint_owners(grievance_id, bot_id, peer)
SELECT g.id,c.sender,c.peer FROM channel_conversations c
JOIN grievances g ON g.public_id=c.state->>'public_id'
WHERE c.channel='telegram' AND g.channel='telegram'
ON CONFLICT(grievance_id) DO NOTHING;
INSERT INTO intake_owners(session_id,bot_id,peer)
SELECT s.id,c.sender,c.peer FROM channel_conversations c
JOIN intake_sessions s ON s.id::text=c.state->>'session_id'
WHERE c.channel='telegram'
ON CONFLICT(session_id) DO NOTHING;
