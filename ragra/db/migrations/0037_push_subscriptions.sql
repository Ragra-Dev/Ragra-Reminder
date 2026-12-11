-- 0037_push_subscriptions
--
-- One row per browser/phone that allowed Ragra notifications (Web Push).
-- `endpoint` is the push service address the browser gave us; it is unique, so
-- allowing again from the same browser just refreshes the row. p256dh and auth
-- are the browser's public encryption keys for that endpoint - not secrets.

CREATE TABLE IF NOT EXISTS push_subscriptions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    endpoint    TEXT NOT NULL UNIQUE,
    p256dh      TEXT NOT NULL,
    auth        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_push_subscriptions_user ON push_subscriptions(user_id);
