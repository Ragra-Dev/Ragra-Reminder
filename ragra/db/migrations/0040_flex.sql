-- 0040_flex
--
-- Student Flex marks and transcript, one row per account. `data` is the parsed
-- snapshot as JSON; the Flex pages themselves are never stored, and Ragra never
-- receives the Flex password or session. The phone app proves who it is with a
-- token; only the hashes of the token and the one-time linking code are kept.

CREATE TABLE IF NOT EXISTS flex_accounts (
    user_id          INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    code_hash        TEXT,
    code_expires_at  TEXT,
    token_hash       TEXT UNIQUE,
    data             TEXT,
    synced_at        TEXT
);
