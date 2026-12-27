"""What the student has handed in, as Google Classroom sees it.

Classroom is the authority on its own work: handed in means done, and taking
a submission back means it is open again.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any

from ragra.db import repo
from ragra.tz import utc_iso

# RETURNED: the teacher has marked it or handed it back, so nothing is owed.
_HANDED_IN = ("TURNED_IN", "RETURNED")
_TAKEN_BACK = "RECLAIMED_BY_STUDENT"


def is_handed_in(submission: dict[str, Any]) -> bool:
    return submission.get("state") in _HANDED_IN


def _handed_in_at(submission: dict[str, Any]) -> str:
    """When it was handed in, so old work does not count as done this week."""
    stamps = [
        entry["stateHistory"].get("stateTimestamp")
        for entry in submission.get("submissionHistory") or []
        if (entry.get("stateHistory") or {}).get("state") == "TURNED_IN"
    ]
    stamp = max((s for s in stamps if s), default=None) or submission.get("updateTime")
    try:
        return utc_iso(datetime.fromisoformat(str(stamp).replace("Z", "+00:00")))
    except ValueError:
        return utc_iso(datetime.now(timezone.utc))


def apply(
    conn: sqlite3.Connection, *, user_id: int, course_id: int, submissions: list[dict[str, Any]]
) -> int:
    """Bring this course's work in line with its submissions. Returns how many
    tasks became done. Safe to repeat: only a difference writes anything."""
    tasks = {
        row["external_id"]: row
        for row in conn.execute(
            """SELECT id, external_id, status FROM tasks
               WHERE user_id = ? AND course_id = ? AND source_type = 'coursework'""",
            (user_id, course_id),
        ).fetchall()
    }
    done = 0
    for submission in submissions:
        task = tasks.get(submission.get("courseWorkId"))
        if task is None:
            continue
        if is_handed_in(submission) and task["status"] not in ("COMPLETED", "CANCELLED"):
            conn.execute(
                """UPDATE tasks SET status = 'COMPLETED', completed_at = ?, updated_at = ?
                   WHERE id = ? AND user_id = ?""",
                (_handed_in_at(submission), repo.now_iso(), task["id"], user_id),
            )
            repo.record_history(
                conn, user_id=user_id, task_id=task["id"], field_name="status",
                old_value=task["status"], new_value="COMPLETED",
            )
            repo.cancel_pending_reminders(conn, user_id=user_id, task_id=task["id"])
            conn.commit()
            done += 1
        elif submission.get("state") == _TAKEN_BACK and task["status"] == "COMPLETED":
            repo.reopen_completed_task(conn, user_id=user_id, task_id=task["id"])
    return done
