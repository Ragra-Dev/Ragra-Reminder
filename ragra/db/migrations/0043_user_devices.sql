-- Which kinds of device each person opens Ragra on, for the owner's Users page.
CREATE TABLE IF NOT EXISTS user_devices (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    device TEXT NOT NULL,          -- see ragra/visits.py device_type
    last_day TEXT NOT NULL,        -- campus-local date, YYYY-MM-DD
    PRIMARY KEY (user_id, device)
);
