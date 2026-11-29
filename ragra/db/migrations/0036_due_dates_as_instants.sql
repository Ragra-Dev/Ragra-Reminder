-- 0036_due_dates_as_instants
--
-- Manual tasks used to accept a plain date ("2026-09-15") as the due time. Every
-- deadline page, the reminder engine and Google Calendar treat actual_deadline
-- as an exact instant, so a plain date crashed pages and calendar sync. New
-- input is normalised in the web layer; this fixes rows saved before that.
-- A plain date means the end of that day on campus: 23:59 in Asia/Karachi
-- (UTC+5, no daylight saving) = 18:59 UTC.

UPDATE tasks
SET actual_deadline = actual_deadline || 'T18:59:00+00:00'
WHERE actual_deadline GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]';
