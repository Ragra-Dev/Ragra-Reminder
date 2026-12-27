-- What was last written to each Google Calendar event, so an unchanged event
-- is not written again.
ALTER TABLE calendar_events ADD COLUMN body_hash TEXT;
