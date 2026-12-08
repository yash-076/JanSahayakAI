-- Keep existing conversations; add Telegram and a durable per-bot polling cursor.
ALTER TABLE channel_conversations DROP CONSTRAINT IF EXISTS channel_conversations_channel_check;
ALTER TABLE channel_conversations ADD CONSTRAINT channel_conversations_channel_check
    CHECK (channel IN ('whatsapp', 'voice', 'telegram'));
CREATE TABLE IF NOT EXISTS telegram_poll_offsets (
    bot_id TEXT PRIMARY KEY,
    next_update_id BIGINT NOT NULL DEFAULT 0
);
