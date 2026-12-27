-- One row per person per campus day they opened a page, for the owner's Users page.
CREATE TABLE IF NOT EXISTS user_visits (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    day TEXT NOT NULL,             -- campus-local date, YYYY-MM-DD
    pages INTEGER NOT NULL DEFAULT 0,
    last_at TEXT NOT NULL,         -- UTC ISO (+00:00)
    PRIMARY KEY (user_id, day)
);

CREATE INDEX IF NOT EXISTS idx_user_visits_day ON user_visits(day);

-- Start from what the live sessions already know (campus time is UTC+5).
INSERT OR IGNORE INTO user_visits (user_id, day, pages, last_at)
SELECT user_id, date(last_seen_at, '+5 hours'), 0, MAX(last_seen_at)
FROM sessions
GROUP BY user_id, date(last_seen_at, '+5 hours');
