"""Task -> Google Calendar sync.

Idempotent: reuses the stored event id for a (task, kind) pair so repeated
runs update the existing Calendar event rather than creating a duplicate.
Completed or cancelled tasks that already have an event get that event
removed. Missed tasks keep their event as a historical marker of when the
work was due.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta
from typing import Any

from ragra.adapters.calendar import CalendarClient
from ragra.db import repo

EVENT_KIND_ACTUAL_DEADLINE = "ACTUAL_DEADLINE"


def _shift_minutes(iso_dt: str, minutes: int) -> str:
    dt = datetime.fromisoformat(iso_dt)
    return (dt + timedelta(minutes=minutes)).isoformat()


def _event_body(task: sqlite3.Row) -> dict[str, Any]:
    course_label = task["course_code"] or task["course_name"]
    summary = f"{course_label}: {task['title']}" if course_label else task["title"]
    deadline = task["actual_deadline"]
    return {
        "summary": summary,
        "description": f"Ragra academic deadline. Source: {task['source_type']} {task['external_id']}",
        "start": {"dateTime": _shift_minutes(deadline, -15)},
        "end": {"dateTime": deadline},
    }


def _remember_body(conn: sqlite3.Connection, user_id: int, event_id: str, body_hash: str) -> None:
    conn.execute(
        "UPDATE calendar_events SET body_hash = ? WHERE user_id = ? AND google_event_id = ?",
        (body_hash, user_id, event_id),
    )
    conn.commit()


def sync_task_event(
    conn: sqlite3.Connection,
    client: CalendarClient,
    *,
    user_id: int,
    calendar_id: str,
    task_id: int,
    kind: str = EVENT_KIND_ACTUAL_DEADLINE,
) -> str:
    """Reconcile a single task's calendar event.

    Returns 'created', 'updated', 'unchanged', 'removed', or 'skipped'.

    `calendar_id` names a calendar in the *caller's* Google account, so the
    task lookup is scoped to user_id: writing one user's deadline into
    another user's calendar would be a disclosure the Calendar API itself
    cannot catch.
    """
    task = conn.execute(
        """SELECT tasks.*, courses.course_code, courses.name AS course_name
           FROM tasks JOIN courses ON courses.id = tasks.course_id
           WHERE tasks.id = ? AND tasks.user_id = ?""",
        (task_id, user_id),
    ).fetchone()
    if task is None or task["relevance"] == "other_audience":
        return "skipped"

    existing = repo.get_calendar_event(conn, user_id=user_id, task_id=task_id, kind=kind)

    should_have_event = (
        task["actual_deadline"] is not None
        and task["status"] not in ("CANCELLED", "COMPLETED")
    )

    if not should_have_event:
        if existing is not None:
            client.delete_event(calendar_id, existing["google_event_id"])
            repo.delete_calendar_event_record(conn, user_id=user_id, task_id=task_id, kind=kind)
            return "removed"
        return "skipped"

    body = _event_body(task)
    body_hash = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()

    # Writing an identical event again every run is what exhausts Google's
    # rate limit, so only send what changed.
    if existing is not None and existing["body_hash"] == body_hash:
        return "unchanged"

    if existing is None:
        if task["source_type"] == "coursework" and task["actual_deadline"] <= task["created_at"]:
            return "skipped"  # already over when Ragra first saw it
        event = client.create_event(calendar_id, body)
        repo.record_calendar_event(
            conn, user_id=user_id, task_id=task_id, kind=kind, event_id=event["id"]
        )
        _remember_body(conn, user_id, event["id"], body_hash)
        return "created"

    client.update_event(calendar_id, existing["google_event_id"], body)
    repo.record_calendar_event(
        conn, user_id=user_id, task_id=task_id, kind=kind, event_id=existing["google_event_id"]
    )
    _remember_body(conn, user_id, existing["google_event_id"], body_hash)
    return "updated"


def sync_all_task_events(
    conn: sqlite3.Connection, client: CalendarClient, *, user_id: int, calendar_id: str
) -> dict[str, int]:
    """Reconcile every task that either has a deadline or still has a
    stored Ragra-owned event (so removal happens even if the deadline was
    since cleared). Safe to call every sync cycle - see sync_task_event."""
    task_ids = {
        row["id"]
        for row in conn.execute(
            "SELECT id FROM tasks WHERE user_id = ? AND actual_deadline IS NOT NULL", (user_id,)
        ).fetchall()
    }
    task_ids |= {
        row["task_id"]
        for row in conn.execute(
            "SELECT DISTINCT task_id FROM calendar_events WHERE user_id = ? AND task_id IS NOT NULL",
            (user_id,),
        ).fetchall()
    }

    counts = {"created": 0, "updated": 0, "unchanged": 0, "removed": 0, "skipped": 0}
    for task_id in sorted(task_ids):
        outcome = sync_task_event(
            conn, client, user_id=user_id, calendar_id=calendar_id, task_id=task_id
        )
        counts[outcome] += 1
    return counts
