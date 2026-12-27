"""Data access layer. Every write here is idempotent by design: re-running a
sync or reminder pass must never duplicate a course, task, history entry, or
reminder.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# The pseudo-course every manually created task belongs to (migration 0007).
PERSONAL_COURSE_EXTERNAL_ID = "__personal__"
MANUAL_SOURCE_TYPE = "manual"


class TaskSourceViolation(RuntimeError):
    """An attempt to perform a manual-task operation on a Classroom-sourced
    task. Raised, never silently ignored: Classroom is authoritative for the
    tasks it owns, and quietly discarding such a write would leave the user
    believing an edit had been applied.

    See docs/INTERFACES.md contract #5 for exactly which fields are
    Ragra-owned (personal deadline, completion - editable on any task) and
    which are Classroom-authoritative (never user-writable)."""


def _require_manual_task(
    conn: sqlite3.Connection, *, user_id: int, task_id: int, operation: str
) -> sqlite3.Row:
    """Guard for manual-task operations. Scoped by user_id as well as
    source_type, so a task belonging to *another* user is indistinguishable
    from one that does not exist - this is the IDOR defence for every
    task-mutating route, not merely the manual/Classroom boundary check."""
    row = conn.execute(
        "SELECT id, source_type FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id)
    ).fetchone()
    if row is None:
        raise TaskSourceViolation(f"cannot {operation}: task {task_id} does not exist")
    if row["source_type"] != MANUAL_SOURCE_TYPE:
        raise TaskSourceViolation(
            f"cannot {operation}: task {task_id} is Classroom-sourced "
            f"({row['source_type']}) and is not editable"
        )
    return row


# ---------------------------------------------------------------------------
# Users (tenant anchor - migration 0009)
# ---------------------------------------------------------------------------


def list_users(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT * FROM users ORDER BY id").fetchall()


def get_user(conn: sqlite3.Connection, *, user_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_google_sub(conn: sqlite3.Connection, *, google_sub: str) -> sqlite3.Row | None:
    """Look a user up by Google's stable subject id - the only identity key.
    Never look a user up by email: a Google account's email can change while
    its subject id cannot, so email matching would let one account silently
    inherit another's data."""
    return conn.execute("SELECT * FROM users WHERE google_sub = ?", (google_sub,)).fetchone()


def unlinked_user_id(conn: sqlite3.Connection) -> int | None:
    """The id of the single pre-identity owner row (google_sub IS NULL), or
    None if there isn't exactly one.

    This exists for one narrow purpose: the database predates any concept of
    identity, so all of its existing data belongs to an owner who has never
    signed in. Sign-in (P3-5) adopts that row rather than creating a second
    user, which is what stops the entire existing history from becoming
    orphaned the moment authentication is introduced.

    Deliberately returns None when more than one unlinked row exists - an
    ambiguous adoption must fail loudly rather than pick one."""
    rows = conn.execute("SELECT id FROM users WHERE google_sub IS NULL").fetchall()
    return rows[0]["id"] if len(rows) == 1 else None


def delete_user(conn: sqlite3.Connection, *, user_id: int) -> bool:
    """Delete an account and, by cascade, everything it owns.

    Foreign keys are asserted on rather than assumed: SQLite enforces
    ON DELETE CASCADE only when the pragma is enabled for the connection,
    and a delete with it off would leave every child row behind as an
    orphan - the exact opposite of what deleting an account is supposed to
    mean. See ragra/db/connection.py, which enables it, and the cascade
    tests in tests/test_account_deletion.py, which prove each table is
    actually reached."""
    enabled = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    if not enabled:
        raise RuntimeError(
            "refusing to delete a user with foreign keys disabled: the cascade "
            "would silently leave that user's data behind"
        )
    cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Per-user Google authorization (migration 0023)
#
# The ciphertext never leaves this section as ciphertext and never enters it
# as plaintext: encryption happens at the boundary in ragra/adapters, so a
# caller cannot accidentally store a raw token by calling the wrong
# function. What is stored here is opaque to the repository layer.
# ---------------------------------------------------------------------------


def store_google_credentials(
    conn: sqlite3.Connection, *, user_id: int, service: str, ciphertext: bytes, scopes: str
) -> None:
    """Insert or replace one user's authorization for one service."""
    now = now_iso()
    conn.execute(
        """INSERT INTO google_credentials (user_id, service, ciphertext, scopes, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT(user_id, service) DO UPDATE SET
             ciphertext = excluded.ciphertext,
             scopes = excluded.scopes,
             updated_at = excluded.updated_at""",
        (user_id, service, ciphertext, scopes, now, now),
    )
    conn.commit()


def get_google_credentials(
    conn: sqlite3.Connection, *, user_id: int, service: str
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM google_credentials WHERE user_id = ? AND service = ?",
        (user_id, service),
    ).fetchone()


def google_credential_scopes(
    conn: sqlite3.Connection, *, user_id: int, service: str
) -> str | None:
    """What this user actually granted, answerable without the encryption
    key - which is what lets a status command be useful on a machine that
    deliberately does not hold the key."""
    row = conn.execute(
        "SELECT scopes FROM google_credentials WHERE user_id = ? AND service = ?",
        (user_id, service),
    ).fetchone()
    return row["scopes"] if row else None


def delete_google_credentials(
    conn: sqlite3.Connection, *, user_id: int, service: str | None = None
) -> int:
    """Revoke locally. `service=None` removes every service for this user -
    used when disconnecting an account entirely."""
    if service is None:
        cur = conn.execute("DELETE FROM google_credentials WHERE user_id = ?", (user_id,))
    else:
        cur = conn.execute(
            "DELETE FROM google_credentials WHERE user_id = ? AND service = ?",
            (user_id, service),
        )
    conn.commit()
    return cur.rowcount


# ---------------------------------------------------------------------------
# Credential health (migration 0026) - see ragra/adapters/credential_health.py
# for the state machine and classification this table exists to persist.
# ---------------------------------------------------------------------------


# Three outcomes, not two. "The credential worked" and "there is no
# credential to try" both end a failure streak, but only the first is
# evidence the credential ever worked - conflating them made a
# never-connected service report a `last_success_at`, which the account
# page then rendered as "Last worked: <now>" for something that has never
# worked at all.
WORKED = "worked"        # a real credential was successfully used
FAILED = "failed"        # a real credential was tried and failed
NOTHING_TO_TRY = "none"  # no credential exists; not success, not failure


def record_credential_attempt(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    service: str,
    state: str,
    outcome: str,
    error_category: str | None = None,
    error_detail: str | None = None,
    now: str | None = None,
) -> None:
    """Record the outcome of one credential use/refresh attempt.

    Always writes last_attempt_at. last_success_at advances only on
    WORKED - never on NOTHING_TO_TRY, which is what kept a
    never-connected service from claiming it had once worked.
    first_failure_at is set the moment a streak begins and cleared the
    moment it ends (by either WORKED or NOTHING_TO_TRY), so it always
    answers "how long has *this* outage lasted", not "when did this ever
    first fail"."""
    if outcome not in (WORKED, FAILED, NOTHING_TO_TRY):
        raise ValueError(f"unknown credential attempt outcome {outcome!r}")

    now = now or now_iso()
    existing = conn.execute(
        "SELECT first_failure_at FROM credential_health WHERE user_id = ? AND service = ?",
        (user_id, service),
    ).fetchone()

    if outcome != FAILED:
        first_failure_at = None
    elif existing is not None and existing["first_failure_at"] is not None:
        first_failure_at = existing["first_failure_at"]
    else:
        first_failure_at = now

    worked = outcome == WORKED
    conn.execute(
        """INSERT INTO credential_health
               (user_id, service, state, last_attempt_at, last_success_at,
                first_failure_at, last_error_category, last_error_detail, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(user_id, service) DO UPDATE SET
             state = excluded.state,
             last_attempt_at = excluded.last_attempt_at,
             last_success_at = CASE WHEN ? THEN excluded.last_attempt_at
                                     ELSE credential_health.last_success_at END,
             first_failure_at = excluded.first_failure_at,
             last_error_category = excluded.last_error_category,
             last_error_detail = excluded.last_error_detail,
             updated_at = excluded.updated_at""",
        (
            user_id, service, state, now, now if worked else None,
            first_failure_at, error_category, error_detail, now,
            worked,
        ),
    )
    conn.commit()


def get_credential_health(
    conn: sqlite3.Connection, *, user_id: int, service: str
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM credential_health WHERE user_id = ? AND service = ?",
        (user_id, service),
    ).fetchone()


def list_credential_health(conn: sqlite3.Connection, *, user_id: int) -> list[sqlite3.Row]:
    """Every service's credential health for one account - what the account
    page renders, in one query."""
    return conn.execute(
        "SELECT * FROM credential_health WHERE user_id = ? ORDER BY service", (user_id,)
    ).fetchall()


# ---------------------------------------------------------------------------
# Google reconnect flow (migration 0027) - the low-friction "Reconnect"
# action on the account page. See ragra/web/google_reconnect.py.
# ---------------------------------------------------------------------------


def begin_google_reconnect(
    conn: sqlite3.Connection,
    *,
    state_hash: str,
    user_id: int,
    service: str,
    code_verifier: str,
    now: str,
    expires_at: str,
) -> None:
    conn.execute(
        """INSERT INTO google_reconnect_states
               (state_hash, user_id, service, code_verifier, created_at, expires_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (state_hash, user_id, service, code_verifier, now, expires_at),
    )
    conn.commit()


def consume_google_reconnect(
    conn: sqlite3.Connection, *, state_hash: str
) -> sqlite3.Row | None:
    """Look up and delete a reconnect attempt by its state hash, atomically.

    ragra:token-scoped - like oauth state and session lookup, resolving
    which user/service this callback belongs to is exactly what this
    function does, so it cannot itself require the user_id it is about to
    reveal.

    `DELETE ... RETURNING` rather than SELECT-then-DELETE deliberately:
    the two-statement form leaves a window in which two concurrent
    callbacks presenting the same state can both read the row before
    either deletes it, so "single use" would be enforced by Google
    rejecting the replayed authorization code rather than by Ragra. One
    statement makes exactly one caller receive the row."""
    row = conn.execute(
        "DELETE FROM google_reconnect_states WHERE state_hash = ? RETURNING *", (state_hash,)
    ).fetchone()
    conn.commit()
    return row


def purge_expired_google_reconnect_states(conn: sqlite3.Connection, *, now: str) -> int:
    """Housekeeping for abandoned reconnect attempts.

    ragra:cross-user - strictly age-based, returns only a count, same
    reasoning as purge_old_tick_sessions and purge_expired_sessions."""
    cur = conn.execute("DELETE FROM google_reconnect_states WHERE expires_at <= ?", (now,))
    conn.commit()
    return cur.rowcount


# ---------------------------------------------------------------------------
# Courses
# ---------------------------------------------------------------------------


def upsert_course(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    external_id: str,
    name: str,
    section: str | None,
    teacher: str | None,
    course_code: str | None,
    state: str,
) -> int:
    now = now_iso()
    row = conn.execute(
        "SELECT id FROM courses WHERE user_id = ? AND external_id = ?", (user_id, external_id)
    ).fetchone()
    if row is None:
        cur = conn.execute(
            """INSERT INTO courses
               (user_id, external_id, course_code, name, section, teacher, state, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, external_id, course_code, name, section, teacher, state, now, now),
        )
        conn.commit()
        return cur.lastrowid

    conn.execute(
        """UPDATE courses
           SET course_code = ?, name = ?, section = ?, teacher = ?, state = ?, updated_at = ?
           WHERE id = ? AND user_id = ?""",
        (course_code, name, section, teacher, state, now, row["id"], user_id),
    )
    conn.commit()
    return row["id"]


def update_course_state_if_known(
    conn: sqlite3.Connection, *, user_id: int, external_id: str, state: str
) -> None:
    """Keep a previously-synced course's stored state accurate even after
    Ragra stops actively syncing it (e.g. it goes ARCHIVED at the source and
    the sync loop stops discovering new items for it). Update-only - never
    creates a course row, since a course Ragra has never held data for is
    simply irrelevant. This is what lets due_pending_reminders exclude tasks
    tied to a since-archived course without deleting any of their history."""
    conn.execute(
        "UPDATE courses SET state = ?, updated_at = ? WHERE user_id = ? AND external_id = ?",
        (state, now_iso(), user_id, external_id),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------


@dataclass
class TaskUpsertResult:
    task_id: int
    created: bool
    deadline_changed: bool = False
    old_deadline: str | None = None
    new_deadline: str | None = None
    other_fields_changed: list[str] = field(default_factory=list)


_TRACKED_FIELDS = ("title", "description", "link", "actual_deadline")


def get_task_by_source(
    conn: sqlite3.Connection, *, user_id: int, course_id: int, source_type: str, external_id: str
) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT * FROM tasks
           WHERE user_id = ? AND course_id = ? AND source_type = ? AND external_id = ?""",
        (user_id, course_id, source_type, external_id),
    ).fetchone()


def upsert_task_from_source(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    course_id: int,
    source_type: str,
    external_id: str,
    title: str,
    description: str | None,
    link: str | None,
    kind: str,
    actual_deadline: str | None,
    source_published_at: str | None,
    source_updated_at: str | None,
) -> TaskUpsertResult:
    now = now_iso()
    existing = get_task_by_source(
        conn, user_id=user_id, course_id=course_id, source_type=source_type, external_id=external_id
    )

    if existing is None:
        initial_status = "ACTION_REQUIRED" if kind == "ACTIONABLE" else "DISCOVERED"
        cur = conn.execute(
            """INSERT INTO tasks
               (user_id, course_id, source_type, external_id, title, description, link, kind, status,
                actual_deadline, personal_deadline, source_published_at, source_updated_at,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)""",
            (
                user_id, course_id, source_type, external_id, title, description, link, kind,
                initial_status, actual_deadline, source_published_at, source_updated_at,
                now, now,
            ),
        )
        task_id = cur.lastrowid
        record_history(
            conn, user_id=user_id, task_id=task_id, field_name="created",
            old_value=None, new_value=title,
        )
        conn.commit()
        return TaskUpsertResult(task_id=task_id, created=True)

    task_id = existing["id"]

    # Short-circuit: if the source hasn't changed since we last saw it, skip
    # comparison entirely. Classroom's updateTime is the cheap idempotency
    # signal for "nothing to reconcile" on a routine poll.
    if source_updated_at is not None and source_updated_at == existing["source_updated_at"]:
        return TaskUpsertResult(task_id=task_id, created=False)

    new_values = {
        "title": title,
        "description": description,
        "link": link,
        "actual_deadline": actual_deadline,
    }
    changed: list[str] = []
    deadline_changed = False
    old_deadline = existing["actual_deadline"]
    for field_name in _TRACKED_FIELDS:
        old_value = existing[field_name]
        new_value = new_values[field_name]
        if old_value != new_value:
            changed.append(field_name)
            record_history(
                conn, user_id=user_id, task_id=task_id, field_name=field_name,
                old_value=old_value, new_value=new_value,
            )
            if field_name == "actual_deadline":
                deadline_changed = True

    conn.execute(
        """UPDATE tasks
           SET title = ?, description = ?, link = ?, actual_deadline = ?,
               source_updated_at = ?, updated_at = ?
           WHERE id = ? AND user_id = ?""",
        (title, description, link, actual_deadline, source_updated_at, now, task_id, user_id),
    )
    conn.commit()

    return TaskUpsertResult(
        task_id=task_id,
        created=False,
        deadline_changed=deadline_changed,
        old_deadline=old_deadline if deadline_changed else None,
        new_deadline=actual_deadline if deadline_changed else None,
        other_fields_changed=[f for f in changed if f != "actual_deadline"],
    )


def record_history(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    task_id: int,
    field_name: str,
    old_value: str | None,
    new_value: str | None,
) -> None:
    conn.execute(
        """INSERT INTO task_history (user_id, task_id, changed_at, field, old_value, new_value)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (user_id, task_id, now_iso(), field_name, old_value, new_value),
    )


def personal_course_id(conn: sqlite3.Connection, *, user_id: int) -> int:
    """The pseudo-course this user's manual tasks belong to.

    Migration 0007 seeded one such course and migration 0010 handed it to the
    first user. Every later user gets their own on demand, because the
    pseudo-course is the parent of that user's manual tasks and so must never
    be shared across accounts."""
    row = conn.execute(
        "SELECT id FROM courses WHERE user_id = ? AND external_id = ?",
        (user_id, PERSONAL_COURSE_EXTERNAL_ID),
    ).fetchone()
    if row is not None:
        return row["id"]

    now = now_iso()
    cur = conn.execute(
        """INSERT INTO courses (user_id, external_id, name, course_code, section, state,
                                created_at, updated_at)
           VALUES (?, ?, 'Personal', NULL, NULL, 'ACTIVE', ?, ?)""",
        (user_id, PERSONAL_COURSE_EXTERNAL_ID, now, now),
    )
    return cur.lastrowid


def create_manual_task(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    title: str,
    description: str | None = None,
    actual_deadline: str | None = None,
    personal_deadline: str | None = None,
) -> int:
    """Create a task the user owns outright.

    `actual_deadline` carries the user's own stated due time. That is not a
    contradiction of docs/DOMAIN.md - actual_deadline means "the
    authoritative deadline for this task", and for a manual task the user
    *is* the authority, there being no external source. Keeping it in the
    same column is what lets manual tasks reuse reminder scheduling,
    overdue/missed transitions and every deadline query unchanged, instead
    of growing a parallel set of manual-only code paths. personal_deadline
    keeps its usual separate meaning: when the user intends to do the work.

    source_type and external_id are derived here, never accepted as
    parameters (docs/INTERFACES.md contract #5).
    """
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("a manual task needs a title")

    now = now_iso()
    initial_status = "PLANNED" if personal_deadline else "ACTION_REQUIRED"
    cur = conn.execute(
        """INSERT INTO tasks
           (user_id, course_id, source_type, external_id, title, description, link, kind, status,
            actual_deadline, personal_deadline, source_published_at, source_updated_at,
            created_at, updated_at)
           VALUES (?, ?, ?, NULL, ?, ?, NULL, 'ACTIONABLE', ?, ?, ?, NULL, NULL, ?, ?)""",
        (
            user_id, personal_course_id(conn, user_id=user_id), MANUAL_SOURCE_TYPE, clean_title,
            description, initial_status, actual_deadline, personal_deadline, now, now,
        ),
    )
    task_id = cur.lastrowid
    record_history(
        conn, user_id=user_id, task_id=task_id, field_name="created",
        old_value=None, new_value=clean_title,
    )
    conn.commit()
    return task_id


def update_manual_task(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    task_id: int,
    title: str | None = None,
    description: str | None = None,
    actual_deadline: str | None = None,
) -> None:
    """Edit a manual task's own fields. Raises TaskSourceViolation for any
    Classroom-sourced task - those fields belong to Classroom and are
    rewritten by the next sync regardless, so allowing an edit would be
    both a boundary violation and a lie to the user.

    Only the arguments actually supplied are changed; passing nothing is a
    no-op rather than a silent wipe of every field."""
    _require_manual_task(conn, user_id=user_id, task_id=task_id, operation="edit task")

    updates: dict[str, str | None] = {}
    if title is not None:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("a manual task needs a title")
        updates["title"] = clean_title
    if description is not None:
        updates["description"] = description
    if actual_deadline is not None:
        updates["actual_deadline"] = actual_deadline
    if not updates:
        return

    existing = conn.execute(
        "SELECT title, description, actual_deadline FROM tasks WHERE id = ? AND user_id = ?",
        (task_id, user_id),
    ).fetchone()

    assignments = ", ".join(f"{column} = ?" for column in updates)
    conn.execute(
        f"UPDATE tasks SET {assignments}, updated_at = ? WHERE id = ? AND user_id = ?",
        (*updates.values(), now_iso(), task_id, user_id),
    )
    for column, new_value in updates.items():
        if existing[column] != new_value:
            record_history(
                conn, user_id=user_id, task_id=task_id, field_name=column,
                old_value=existing[column], new_value=new_value,
            )
    conn.commit()


def manual_tasks(
    conn: sqlite3.Connection, *, user_id: int, include_finished: bool = False
) -> list[sqlite3.Row]:
    clause = "" if include_finished else "AND tasks.status NOT IN ('COMPLETED', 'CANCELLED')"
    return conn.execute(
        f"""SELECT tasks.*, courses.course_code, courses.name AS course_name
            FROM tasks JOIN courses ON courses.id = tasks.course_id
            WHERE tasks.user_id = ? AND tasks.source_type = '{MANUAL_SOURCE_TYPE}' {clause}
            ORDER BY COALESCE(tasks.actual_deadline, tasks.personal_deadline) IS NULL,
                     COALESCE(tasks.actual_deadline, tasks.personal_deadline) ASC""",
        (user_id,),
    ).fetchall()


# Work whose deadline had already passed when Ragra first saw it belongs to the
# time before the person connected. It is kept, but not listed.
_LIVE_WHEN_FOUND = "(tasks.source_type != 'coursework' OR tasks.actual_deadline > tasks.created_at)"

# A post up to this old when Ragra first saw it still counts as news.
_NEWS_BEFORE_CONNECT = timedelta(days=7)


def _was_news_when_found(row: sqlite3.Row) -> bool:
    try:
        posted, found = (
            datetime.fromisoformat(str(row[name]).replace("Z", "+00:00"))
            for name in ("source_published_at", "created_at")
        )
        return found - posted <= _NEWS_BEFORE_CONNECT
    except (TypeError, ValueError):
        return True


def open_announcements(
    conn: sqlite3.Connection, *, user_id: int, limit: int | None = None, include_past: bool = False
) -> list[sqlite3.Row]:
    """Announcements still awaiting triage, newest first. Archived ones drop
    out; already-actioned ones stay but carry their child task's id so the
    UI can show that they were handled. Posts from well before the person
    connected are left out unless include_past."""
    sql = """SELECT tasks.*, courses.course_code, courses.name AS course_name,
                    (SELECT child.id FROM tasks child
                      WHERE child.parent_task_id = tasks.id
                        AND child.status NOT IN ('CANCELLED')
                      LIMIT 1) AS child_task_id
             FROM tasks JOIN courses ON courses.id = tasks.course_id
             WHERE tasks.user_id = ?
               AND tasks.source_type = 'announcement'
               AND tasks.status NOT IN ('ARCHIVED', 'CANCELLED')
               AND tasks.relevance != 'other_audience'
             ORDER BY COALESCE(tasks.source_published_at, tasks.created_at) DESC"""
    rows = conn.execute(sql, (user_id,)).fetchall()
    if not include_past:
        rows = [row for row in rows if _was_news_when_found(row)]
    return rows if limit is None else rows[:limit]


def archive_task(conn: sqlite3.Connection, *, user_id: int, task_id: int) -> None:
    """Mark a task as triaged-and-done-with. Allowed on any task, including
    Classroom-sourced ones: like completion, this is a Ragra-owned fact
    about the user's own handling of the item, not a claim about whether it
    still exists at the source. Distinct from cancellation, which asserts
    the task should not exist at all and is therefore restricted to manual
    tasks (docs/INTERFACES.md contract #5)."""
    now = now_iso()
    row = conn.execute(
        "SELECT status FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id)
    ).fetchone()
    if row is None or row["status"] == "ARCHIVED":
        return
    conn.execute(
        "UPDATE tasks SET status = 'ARCHIVED', updated_at = ? WHERE id = ? AND user_id = ?",
        (now, task_id, user_id),
    )
    record_history(
        conn, user_id=user_id, task_id=task_id, field_name="status",
        old_value=row["status"], new_value="ARCHIVED",
    )
    conn.commit()


def create_task_from_announcement(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    announcement_task_id: int,
    title: str | None = None,
    actual_deadline: str | None = None,
    personal_deadline: str | None = None,
) -> int:
    """Turn an announcement into a personal task the user owns.

    Idempotent by the parent link, not by title: submitting the form twice
    (or a browser retrying a POST) returns the existing child rather than
    creating a duplicate. The announcement itself is never modified - it
    stays exactly as Classroom published it.
    """
    announcement = conn.execute(
        "SELECT id, title, source_type FROM tasks WHERE id = ? AND user_id = ?",
        (announcement_task_id, user_id),
    ).fetchone()
    if announcement is None:
        raise ValueError(f"announcement task {announcement_task_id} does not exist")
    if announcement["source_type"] != "announcement":
        raise ValueError(
            f"task {announcement_task_id} is not an announcement "
            f"(source_type={announcement['source_type']})"
        )

    existing = conn.execute(
        """SELECT id FROM tasks
           WHERE user_id = ? AND parent_task_id = ? AND status NOT IN ('CANCELLED') LIMIT 1""",
        (user_id, announcement_task_id),
    ).fetchone()
    if existing is not None:
        return existing["id"]

    task_id = create_manual_task(
        conn,
        user_id=user_id,
        title=title or announcement["title"],
        description=None,
        actual_deadline=actual_deadline,
        personal_deadline=personal_deadline,
    )
    conn.execute(
        "UPDATE tasks SET parent_task_id = ? WHERE id = ? AND user_id = ?",
        (announcement_task_id, task_id, user_id),
    )
    conn.commit()
    return task_id


def set_task_relevance(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    task_id: int,
    relevance: str,
    reason: str | None,
    computed_at: str | None = None,
    commit: bool = True,
) -> bool:
    """Persist the section-relevance decision for a task. Returns True if the
    stored decision actually changed.

    Writing is skipped entirely when the decision is unchanged, so a routine
    re-sync neither churns updated_at nor floods task_history - the decision
    is derived from title/description/profile, all of which are stable
    between polls.

    A decision never removes a task. An explicit audience filter can hide it
    from queues and lists while leaving its stored record available.
    """
    row = conn.execute(
        "SELECT relevance, relevance_reason FROM tasks WHERE id = ? AND user_id = ?",
        (task_id, user_id),
    ).fetchone()
    if row is None:
        return False
    if row["relevance"] == relevance and row["relevance_reason"] == reason:
        return False

    conn.execute(
        """UPDATE tasks SET relevance = ?, relevance_reason = ?, relevance_computed_at = ?
           WHERE id = ? AND user_id = ?""",
        (relevance, reason, computed_at or now_iso(), task_id, user_id),
    )
    record_history(
        conn, user_id=user_id, task_id=task_id, field_name="relevance",
        old_value=row["relevance"], new_value=relevance,
    )
    if commit:
        conn.commit()
    return True


def set_personal_deadline(
    conn: sqlite3.Connection, *, user_id: int, task_id: int, personal_deadline: str
) -> None:
    row = conn.execute(
        "SELECT personal_deadline FROM tasks WHERE id = ? AND user_id = ?", (task_id, user_id)
    ).fetchone()
    if row is None:
        # Somebody else's task, or none at all. Returning without writing is
        # what keeps a rejected cross-account write from leaving a history
        # row behind - the audit trail must record only changes that
        # actually happened.
        return
    old_value = row["personal_deadline"]
    conn.execute(
        """UPDATE tasks
           SET personal_deadline = ?,
               status = CASE WHEN status = 'ACTION_REQUIRED' THEN 'PLANNED' ELSE status END,
               updated_at = ?
           WHERE id = ? AND user_id = ?""",
        (personal_deadline, now_iso(), task_id, user_id),
    )
    record_history(
        conn, user_id=user_id, task_id=task_id, field_name="personal_deadline",
        old_value=old_value, new_value=personal_deadline,
    )
    conn.commit()


def mark_completed(conn: sqlite3.Connection, *, user_id: int, task_id: int) -> None:
    now = now_iso()
    cur = conn.execute(
        """UPDATE tasks SET status = 'COMPLETED', completed_at = ?, updated_at = ?
           WHERE id = ? AND user_id = ?""",
        (now, now, task_id, user_id),
    )
    # History follows the UPDATE's own rowcount rather than being written
    # unconditionally: a write that the ownership filter rejected changed
    # nothing, so recording it would both falsify the victim's audit trail
    # and attach a row referencing their task to the caller.
    if cur.rowcount:
        record_history(
            conn, user_id=user_id, task_id=task_id, field_name="status",
            old_value=None, new_value="COMPLETED",
        )
    conn.commit()


def reopen_completed_task(conn: sqlite3.Connection, *, user_id: int, task_id: int) -> None:
    """Undo mark_completed: reopen the task and bring back its still-future
    reminders. Does nothing unless this user's task is currently COMPLETED."""
    now = now_iso()
    cur = conn.execute(
        """UPDATE tasks SET status = CASE WHEN personal_deadline IS NULL THEN 'ACTION_REQUIRED' ELSE 'PLANNED' END,
                  completed_at = NULL, updated_at = ?
           WHERE id = ? AND user_id = ? AND status = 'COMPLETED'""",
        (now, task_id, user_id),
    )
    if cur.rowcount:  # see mark_completed
        conn.execute(
            """UPDATE reminders SET status = 'PENDING'
               WHERE task_id = ? AND user_id = ? AND status = 'CANCELLED' AND scheduled_for > ?""",
            (task_id, user_id, now),
        )
        record_history(
            conn, user_id=user_id, task_id=task_id, field_name="status",
            old_value="COMPLETED", new_value="REOPENED",
        )
    conn.commit()


def mark_missed(conn: sqlite3.Connection, *, user_id: int, task_id: int) -> None:
    now = now_iso()
    cur = conn.execute(
        """UPDATE tasks SET status = 'MISSED', missed_at = ?, updated_at = ?
           WHERE id = ? AND user_id = ? AND status NOT IN ('COMPLETED', 'CANCELLED')""",
        (now, now, task_id, user_id),
    )
    # See mark_completed: no change, no history row. This also removes the
    # duplicate history the terminal-status guard above used to produce when
    # called repeatedly on an already-completed task.
    if cur.rowcount:
        record_history(
            conn, user_id=user_id, task_id=task_id, field_name="status",
            old_value=None, new_value="MISSED",
        )
    conn.commit()


def mark_overdue_tasks_as_missed(conn: sqlite3.Connection, *, user_id: int, now: str) -> list[int]:
    """Reconciliation pass: any task past its actual_deadline that isn't
    completed, cancelled, or already missed transitions to MISSED. Excludes
    already-MISSED tasks explicitly (not just relying on mark_missed's own
    guard) so repeated calls - every sync/tick - never re-touch missed_at or
    append duplicate history rows for a task already marked missed.

    Also cancels the task's own PENDING reminders at the same call site -
    the same pairing already used for completion (see web/app.py) and
    source-side cancellation (see cancel_tasks_missing_from_source) - so a
    task that only just became overdue this tick can never fire a
    now-nonsensical "due soon"/"due in 1 hour" reminder after the fact."""
    rows = conn.execute(
        """SELECT id FROM tasks
           WHERE user_id = ? AND actual_deadline IS NOT NULL AND actual_deadline < ?
           AND status NOT IN ('COMPLETED', 'CANCELLED', 'MISSED')""",
        (user_id, now),
    ).fetchall()
    missed_task_ids = []
    for row in rows:
        mark_missed(conn, user_id=user_id, task_id=row["id"])
        cancel_pending_reminders(conn, user_id=user_id, task_id=row["id"])
        missed_task_ids.append(row["id"])
    return missed_task_ids


def cancel_task_from_source(conn: sqlite3.Connection, *, user_id: int, task_id: int) -> None:
    """System-initiated cancellation, used when Classroom itself stops
    returning an item. Deliberately unguarded: the source is allowed to
    cancel its own tasks. Never call this from a user-facing route - use
    cancel_task, which enforces the boundary."""
    now = now_iso()
    cur = conn.execute(
        """UPDATE tasks SET status = 'CANCELLED', cancelled_at = ?, updated_at = ?
           WHERE id = ? AND user_id = ?""",
        (now, now, task_id, user_id),
    )
    if cur.rowcount:  # see mark_completed
        record_history(
            conn, user_id=user_id, task_id=task_id, field_name="status",
            old_value=None, new_value="CANCELLED",
        )
    conn.commit()


def cancel_task(conn: sqlite3.Connection, *, user_id: int, task_id: int) -> None:
    """User-initiated cancellation. Raises TaskSourceViolation for a
    Classroom-sourced task: whether such a task exists is Classroom's
    decision, not the user's (docs/INTERFACES.md contract #5). Completing it
    is always allowed - that is a Ragra-owned fact about the user's own
    progress."""
    _require_manual_task(conn, user_id=user_id, task_id=task_id, operation="cancel task")
    cancel_task_from_source(conn, user_id=user_id, task_id=task_id)


def cancel_tasks_missing_from_source(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    course_id: int,
    source_type: str,
    seen_external_ids: set[str],
) -> list[int]:
    """A Classroom sync pass that no longer sees a previously-discovered
    coursework/announcement/material item (deleted or unpublished at the
    source) cancels the matching Ragra task and its pending reminders.
    Completed/already-cancelled tasks are left alone - history is never
    erased by a source-side removal."""
    rows = conn.execute(
        """SELECT id, external_id FROM tasks
           WHERE user_id = ? AND course_id = ? AND source_type = ?
           AND status NOT IN ('COMPLETED', 'CANCELLED')""",
        (user_id, course_id, source_type),
    ).fetchall()
    cancelled_task_ids = []
    for row in rows:
        if row["external_id"] not in seen_external_ids:
            cancel_task_from_source(conn, user_id=user_id, task_id=row["id"])
            cancel_pending_reminders(conn, user_id=user_id, task_id=row["id"])
            cancelled_task_ids.append(row["id"])
    return cancelled_task_ids


def tasks_due_between(
    conn: sqlite3.Connection, *, user_id: int, start_iso: str, end_iso: str
) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT tasks.*, courses.course_code, courses.name AS course_name
           FROM tasks JOIN courses ON courses.id = tasks.course_id
           WHERE tasks.user_id = ?
           AND actual_deadline IS NOT NULL AND actual_deadline BETWEEN ? AND ?
           AND status NOT IN ('COMPLETED', 'CANCELLED')
           AND tasks.relevance != 'other_audience'
           ORDER BY actual_deadline ASC""",
        (user_id, start_iso, end_iso),
    ).fetchall()


def tasks_missing_personal_target(conn: sqlite3.Connection, *, user_id: int) -> list[sqlite3.Row]:
    """Actionable tasks that already have an authoritative actual_deadline
    from Classroom but no personal completion target yet - Ragra should
    surface these so the user can decide when they plan to actually do the
    work, independent of (and possibly earlier than) the academic deadline."""
    return conn.execute(
        """SELECT tasks.*, courses.course_code, courses.name AS course_name
           FROM tasks JOIN courses ON courses.id = tasks.course_id
           WHERE tasks.user_id = ? AND kind = 'ACTIONABLE' AND actual_deadline IS NOT NULL
           AND personal_deadline IS NULL AND status NOT IN ('COMPLETED', 'CANCELLED', 'MISSED')
           AND tasks.relevance != 'other_audience'
           ORDER BY actual_deadline ASC""",
        (user_id,),
    ).fetchall()


def overdue_tasks(conn: sqlite3.Connection, *, user_id: int, now: str) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT tasks.*, courses.course_code, courses.name AS course_name
           FROM tasks JOIN courses ON courses.id = tasks.course_id
           WHERE tasks.user_id = ? AND actual_deadline IS NOT NULL AND actual_deadline < ?
           AND status NOT IN ('COMPLETED', 'CANCELLED', 'MISSED')
           AND tasks.relevance != 'other_audience'
           ORDER BY actual_deadline ASC""",
        (user_id, now),
    ).fetchall()


def missed_tasks(
    conn: sqlite3.Connection, *, user_id: int, limit: int | None = None, include_past: bool = False
) -> list[sqlite3.Row]:
    """Tasks whose deadline passed without completion (status MISSED - see
    repo.mark_overdue_tasks_as_missed). Distinct from overdue_tasks(): an
    OVERDUE task is still actionable/pending; MISSED is the terminal state
    a task transitions into once genuinely past due. Neither query overlaps
    the other by construction (overdue_tasks excludes MISSED).

    Ordered by actual_deadline DESC (most recently due first) - not
    missed_at, which only records when Ragra's reconciliation pass noticed
    it and would cluster everything from the same sync run together
    regardless of how old the underlying deadline actually is. limit=None
    (the default) returns everything; pass a limit for a "most recent"
    slice, e.g. for a dashboard summary that shouldn't be dominated by a
    long tail of old items - see count_missed_tasks() for the total."""
    query = """SELECT tasks.*, courses.course_code, courses.name AS course_name
               FROM tasks JOIN courses ON courses.id = tasks.course_id
               WHERE tasks.user_id = ? AND status = 'MISSED'
               AND tasks.relevance != 'other_audience' {live}
               ORDER BY actual_deadline DESC""".format(live="" if include_past else f"AND {_LIVE_WHEN_FOUND}")
    if limit is None:
        return conn.execute(query, (user_id,)).fetchall()
    return conn.execute(query + " LIMIT ?", (user_id, limit)).fetchall()


def count_missed_tasks(conn: sqlite3.Connection, *, user_id: int) -> int:
    return conn.execute(
        f"""SELECT COUNT(*) AS c FROM tasks WHERE user_id = ? AND status = 'MISSED'
            AND relevance != 'other_audience' AND {_LIVE_WHEN_FOUND}""",
        (user_id,),
    ).fetchone()["c"]


def get_task_by_id(conn: sqlite3.Connection, *, user_id: int, task_id: int) -> sqlite3.Row | None:
    """Returns None for a task belonging to anyone else, which is what makes
    every task-detail route a 404 rather than a disclosure."""
    return conn.execute(
        """SELECT tasks.*, courses.course_code, courses.name AS course_name
           FROM tasks JOIN courses ON courses.id = tasks.course_id
           WHERE tasks.id = ? AND tasks.user_id = ?""",
        (task_id, user_id),
    ).fetchone()


def reminders_for_task(
    conn: sqlite3.Connection, *, user_id: int, task_id: int
) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT * FROM reminders WHERE user_id = ? AND task_id = ?
           ORDER BY scheduled_for ASC""",
        (user_id, task_id),
    ).fetchall()


def history_for_task(conn: sqlite3.Connection, *, user_id: int, task_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT * FROM task_history WHERE user_id = ? AND task_id = ?
           ORDER BY changed_at DESC""",
        (user_id, task_id),
    ).fetchall()


def recently_completed_tasks(
    conn: sqlite3.Connection, *, user_id: int, limit: int = 10
) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT tasks.*, courses.course_code, courses.name AS course_name
           FROM tasks JOIN courses ON courses.id = tasks.course_id
           WHERE tasks.user_id = ? AND status = 'COMPLETED'
           AND tasks.relevance != 'other_audience'
           ORDER BY completed_at DESC LIMIT ?""",
        (user_id, limit),
    ).fetchall()


def upcoming_scheduled_reminders(
    conn: sqlite3.Connection, *, user_id: int, now: str, limit: int = 15
) -> list[sqlite3.Row]:
    """PENDING reminders not yet due - "what's coming" for the dashboard,
    distinct from due_pending_reminders (dispatch's "what's due right now")."""
    return conn.execute(
        """SELECT reminders.*, tasks.title AS task_title,
                  COALESCE(courses.course_code, courses.name) AS course_code
           FROM reminders
           JOIN tasks ON tasks.id = reminders.task_id
           JOIN courses ON courses.id = tasks.course_id
           WHERE reminders.user_id = ?
             AND reminders.status = 'PENDING' AND reminders.scheduled_for > ?
             AND tasks.relevance != 'other_audience'
           ORDER BY reminders.scheduled_for ASC LIMIT ?""",
        (user_id, now, limit),
    ).fetchall()


# ---------------------------------------------------------------------------
# Reminders
# ---------------------------------------------------------------------------


def cancel_pending_reminders(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    task_id: int,
    except_types: tuple[str, ...] = (),
) -> None:
    """Cancel this task's pending reminders.

    `except_types` exists for one specific caller: a deadline change
    invalidates the *countdown* (every T_MINUS/DUE_TODAY/FINAL_1H is
    anchored to the old deadline) but does not invalidate the discovery
    ping, which is about the task having appeared at all. Cancelling
    NEW_ASSIGNMENT there and then declining to re-create it - which is
    what task-anchored idempotency correctly does - would silently drop
    the notification entirely. Completion and cancellation still cancel
    everything, which is why this is opt-in rather than the default.
    """
    if except_types:
        placeholders = ",".join("?" for _ in except_types)
        conn.execute(
            f"""UPDATE reminders SET status = 'CANCELLED'
                WHERE user_id = ? AND task_id = ? AND status = 'PENDING'
                  AND reminder_type NOT IN ({placeholders})""",
            (user_id, task_id, *except_types),
        )
    else:
        conn.execute(
            """UPDATE reminders SET status = 'CANCELLED'
               WHERE user_id = ? AND task_id = ? AND status = 'PENDING'""",
            (user_id, task_id),
        )
    conn.commit()


def has_reminder_of_type(
    conn: sqlite3.Connection, *, user_id: int, task_id: int, reminder_type: str
) -> bool:
    """Whether a reminder of this exact type has ever existed for this task,
    in any status.

    Deliberately status-agnostic and type-exact: the generation-side
    invariant in ragra/sync/classroom_sync.py asks "was the discovery
    notification ever created", which a SENT or even CANCELLED row answers
    affirmatively, and which the presence of some *other* reminder type
    (a T_MINUS_3D, say) must never be allowed to answer.
    """
    return conn.execute(
        """SELECT 1 FROM reminders
           WHERE user_id = ? AND task_id = ? AND reminder_type = ? LIMIT 1""",
        (user_id, task_id, reminder_type),
    ).fetchone() is not None


def cancel_backlog_reminders_for_already_overdue_tasks(
    conn: sqlite3.Connection, *, user_id: int
) -> int:
    """Safety net, not a one-off migration: a task whose actual_deadline was
    already at-or-before the moment Ragra first discovered it (its own
    created_at) must never carry pending pre-deadline reminders - those
    reminder windows never meaningfully existed for Ragra to fire. Idempotent
    (cancelling an already-cancelled reminder is a no-op) and safe to run on
    every sync, so it also self-heals data written under an older, buggy
    scheduling rule and covers any future re-import of old material (e.g. an
    archived course reactivated later). Only cancels PENDING rows - SENT
    history is never touched or deleted. Returns the number of reminder rows
    actually cancelled."""
    rows = conn.execute(
        """SELECT tasks.id FROM tasks
           WHERE user_id = ? AND actual_deadline IS NOT NULL AND actual_deadline <= created_at
           AND status NOT IN ('COMPLETED', 'CANCELLED')""",
        (user_id,),
    ).fetchall()

    total_cancelled = 0
    for row in rows:
        task_id = row["id"]
        pending = conn.execute(
            """SELECT COUNT(*) AS c FROM reminders
               WHERE user_id = ? AND task_id = ? AND status = 'PENDING'""",
            (user_id, task_id),
        ).fetchone()["c"]
        if pending:
            cancel_pending_reminders(conn, user_id=user_id, task_id=task_id)
            total_cancelled += pending
    return total_cancelled


def cancel_stray_reminders_for_terminal_tasks(conn: sqlite3.Connection, *, user_id: int) -> int:
    """Safety net, not a one-off migration (same style as
    cancel_backlog_reminders_for_already_overdue_tasks above): a task that is
    COMPLETED, CANCELLED, or MISSED must never carry a PENDING reminder - the
    normal state-transition call sites are supposed to cancel it already
    (see mark_overdue_tasks_as_missed, cancel_task, and web/app.py's complete
    handler), but this self-heals anything written before that pairing
    existed at a given call site, or by any path this doesn't yet cover.
    Idempotent and safe to run on every sync. Only cancels PENDING rows -
    SENT history is never touched or deleted. Returns the number of reminder
    rows actually cancelled."""
    rows = conn.execute(
        """SELECT reminders.id FROM reminders
           JOIN tasks ON tasks.id = reminders.task_id
           WHERE reminders.user_id = ? AND reminders.status = 'PENDING'
           AND tasks.status IN ('COMPLETED', 'CANCELLED', 'MISSED')""",
        (user_id,),
    ).fetchall()
    if not rows:
        return 0
    conn.executemany(
        "UPDATE reminders SET status = 'CANCELLED' WHERE id = ? AND user_id = ?",
        [(row["id"], user_id) for row in rows],
    )
    conn.commit()
    return len(rows)


def insert_reminder_if_absent(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    task_id: int,
    reminder_type: str,
    scheduled_for: str,
    idempotency_key: str,
) -> bool:
    """Returns True if a new reminder row was inserted, False if it already existed.

    Idempotency is per-user (migration 0013 made the key UNIQUE(user_id,
    idempotency_key)); two users may legitimately hold the same key without
    either silently suppressing the other's reminder."""
    cur = conn.execute(
        """INSERT OR IGNORE INTO reminders
           (user_id, task_id, reminder_type, scheduled_for, status, idempotency_key, created_at)
           VALUES (?, ?, ?, ?, 'PENDING', ?, ?)""",
        (user_id, task_id, reminder_type, scheduled_for, idempotency_key, now_iso()),
    )
    conn.commit()
    return cur.rowcount > 0


def _stale_cutoff(now: str) -> str:
    """Oldest scheduled time at which a "deadline reached" alert is still worth
    sending (30 minutes of grace for ticks that were delayed)."""
    moment = datetime.fromisoformat(now)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return (moment - timedelta(minutes=30)).isoformat()


def due_pending_reminders(conn: sqlite3.Connection, *, user_id: int, now: str) -> list[sqlite3.Row]:
    """PENDING reminders due to fire, including ones currently waiting out a
    bounded retry backoff (excluded until next_retry_at passes).

    Two eligibility guards, both defense-in-depth on top of the state
    transitions that are supposed to cancel a reminder proactively: a task
    already MISSED must never fire a "due soon" reminder for a deadline
    that's already passed (mirrors the existing COMPLETED/CANCELLED
    exclusion), and a task whose course is no longer ACTIVE/PROVISIONED
    (archived at the source) must never generate a normal reminder either -
    only currently active/enrolled courses are eligible."""
    return conn.execute(
        """SELECT reminders.*, tasks.title AS task_title, tasks.status AS task_status,
                  COALESCE(courses.course_code, courses.name) AS course_code
           FROM reminders
           JOIN tasks ON tasks.id = reminders.task_id
           JOIN courses ON courses.id = tasks.course_id
           WHERE reminders.user_id = ?
           AND reminders.status = 'PENDING' AND reminders.scheduled_for <= ?
           AND (reminders.next_retry_at IS NULL OR reminders.next_retry_at <= ?)
           AND (
                tasks.status NOT IN ('COMPLETED', 'CANCELLED', 'MISSED')
                -- "Deadline reached" fires at the moment a task turns MISSED, so
                -- it must still go out then - but not days late after downtime.
                OR (reminders.reminder_type = 'DEADLINE_REACHED' AND tasks.status = 'MISSED')
           )
           AND (reminders.reminder_type != 'DEADLINE_REACHED' OR reminders.scheduled_for >= ?)
           AND courses.state IN ('ACTIVE', 'PROVISIONED')
           AND LOWER(tasks.relevance) NOT IN ('other_section', 'other_audience')
           ORDER BY reminders.scheduled_for ASC""",
        (user_id, now, now, _stale_cutoff(now)),
    ).fetchall()


def mark_reminder_for_retry(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    reminder_id: int,
    error: str,
    attempt_count: int,
    next_retry_at: str,
) -> None:
    """A send attempt failed but the bounded retry budget isn't exhausted
    yet - stays PENDING (still a legitimate candidate for dispatch), just
    not eligible again until next_retry_at."""
    conn.execute(
        """UPDATE reminders SET attempt_count = ?, last_error = ?, next_retry_at = ?
           WHERE id = ? AND user_id = ?""",
        (attempt_count, error, next_retry_at, reminder_id, user_id),
    )
    conn.commit()


def mark_reminder_sent(conn: sqlite3.Connection, *, user_id: int, reminder_id: int) -> None:
    conn.execute(
        "UPDATE reminders SET status = 'SENT', sent_at = ? WHERE id = ? AND user_id = ?",
        (now_iso(), reminder_id, user_id),
    )
    conn.commit()


def mark_reminder_failed(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    reminder_id: int,
    error: str,
    attempt_count: int | None = None,
) -> None:
    """Terminal, permanent failure - retries exhausted (or none apply).
    attempt_count is optional so this can still be called directly (e.g. by
    tests or future callers) without a retry context, but the dispatch
    retry path always passes the final attempt count so it's not lost."""
    if attempt_count is None:
        conn.execute(
            "UPDATE reminders SET status = 'FAILED', last_error = ? WHERE id = ? AND user_id = ?",
            (error, reminder_id, user_id),
        )
    else:
        conn.execute(
            """UPDATE reminders SET status = 'FAILED', last_error = ?, attempt_count = ?
               WHERE id = ? AND user_id = ?""",
            (error, attempt_count, reminder_id, user_id),
        )
    conn.commit()


# ---------------------------------------------------------------------------
# Calendar events
#
# One row per (task_id, kind) pair. The stored google_event_id is reused on
# every sync so events are updated in place, never duplicated - the calling
# sync layer is responsible for calling the Calendar API with this same id.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Notification delivery status
# ---------------------------------------------------------------------------


def record_notification_delivery(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    provider: str,
    ok: bool,
    reminder_id: int | None = None,
    category: str | None = None,
    error: str | None = None,
) -> None:
    """Record one provider's attempt. `provider` is the provider's class
    name only - never its configuration, which would put credentials into a
    table the dashboard renders."""
    conn.execute(
        """INSERT INTO notification_deliveries
           (user_id, reminder_id, category, provider, ok, error, attempted_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (user_id, reminder_id, category, provider, 1 if ok else 0, error, now_iso()),
    )
    conn.commit()


def recent_notification_deliveries(
    conn: sqlite3.Connection, *, user_id: int, limit: int = 50
) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT * FROM notification_deliveries WHERE user_id = ?
           ORDER BY attempted_at DESC, id DESC LIMIT ?""",
        (user_id, limit),
    ).fetchall()


def deliveries_for_reminder(
    conn: sqlite3.Connection, *, user_id: int, reminder_id: int
) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM notification_deliveries WHERE user_id = ? AND reminder_id = ? ORDER BY id",
        (user_id, reminder_id),
    ).fetchall()


# ---------------------------------------------------------------------------
# Class reminders (see ragra/reminders/class_reminders.py)
# ---------------------------------------------------------------------------


def insert_class_reminder_if_absent(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    timetable_event_id: int,
    occurrence_date: str,
    reminder_type: str,
    scheduled_for: str,
) -> int | None:
    """Claim one class occurrence for notification. Returns the new row id,
    or None if this occurrence was already claimed.

    The UNIQUE idempotency_key is what makes this safe to call on every
    tick: a second call for the same occurrence inserts nothing, so a class
    can never be announced twice no matter how often the tick runs."""
    key = f"{timetable_event_id}:{occurrence_date}:{reminder_type}"
    cur = conn.execute(
        """INSERT OR IGNORE INTO class_reminders
           (user_id, timetable_event_id, occurrence_date, reminder_type, scheduled_for,
            status, idempotency_key, created_at)
           VALUES (?, ?, ?, ?, ?, 'PENDING', ?, ?)""",
        (user_id, timetable_event_id, occurrence_date, reminder_type, scheduled_for, key, now_iso()),
    )
    conn.commit()
    return cur.lastrowid if cur.rowcount else None


def pending_class_reminders(conn: sqlite3.Connection, *, user_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT class_reminders.*, timetable_events.course_name, timetable_events.room,
                  timetable_events.section, timetable_events.status AS class_status
           FROM class_reminders
           JOIN timetable_events ON timetable_events.id = class_reminders.timetable_event_id
           WHERE class_reminders.user_id = ? AND class_reminders.status = 'PENDING'
           ORDER BY class_reminders.scheduled_for ASC""",
        (user_id,),
    ).fetchall()


def mark_class_reminder_sent(
    conn: sqlite3.Connection, *, user_id: int, class_reminder_id: int
) -> None:
    now = now_iso()
    conn.execute(
        """UPDATE class_reminders
           SET status = 'SENT', sent_at = ?, attempt_count = attempt_count + 1
           WHERE id = ? AND user_id = ?""",
        (now, class_reminder_id, user_id),
    )
    conn.commit()


def record_class_reminder_attempt(
    conn: sqlite3.Connection, *, user_id: int, class_reminder_id: int, error: str, give_up: bool
) -> None:
    """A failed send. Stays PENDING (and is retried on the next tick) while
    the class has not started yet; becomes terminal FAILED once it has,
    because a class reminder delivered after the class began is worse than
    none at all."""
    conn.execute(
        """UPDATE class_reminders
           SET status = CASE WHEN ? THEN 'FAILED' ELSE 'PENDING' END,
               last_error = ?, attempt_count = attempt_count + 1
           WHERE id = ? AND user_id = ?""",
        (1 if give_up else 0, error, class_reminder_id, user_id),
    )
    conn.commit()


def expire_stale_class_reminders(conn: sqlite3.Connection, *, user_id: int, now: str) -> int:
    """Any PENDING class reminder whose class has already started is stale -
    mark it FAILED rather than letting it fire late."""
    cur = conn.execute(
        """UPDATE class_reminders
           SET status = 'FAILED', last_error = 'class already started; reminder expired'
           WHERE user_id = ? AND status = 'PENDING' AND scheduled_for <= ?""",
        (user_id, now),
    )
    conn.commit()
    return cur.rowcount


def get_calendar_event(
    conn: sqlite3.Connection, *, user_id: int, task_id: int, kind: str
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM calendar_events WHERE user_id = ? AND task_id = ? AND kind = ?",
        (user_id, task_id, kind),
    ).fetchone()


def record_calendar_event(
    conn: sqlite3.Connection, *, user_id: int, task_id: int, kind: str, event_id: str
) -> None:
    """Insert or refresh the stored mapping for a Ragra-owned event.

    Idempotent: calling this repeatedly with the same (task_id, kind,
    event_id) never creates a second row.
    """
    now = now_iso()
    conn.execute(
        """INSERT INTO calendar_events (user_id, task_id, kind, google_event_id, updated_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(user_id, google_event_id) DO UPDATE SET updated_at = excluded.updated_at""",
        (user_id, task_id, kind, event_id, now),
    )
    conn.commit()


def delete_calendar_event_record(
    conn: sqlite3.Connection, *, user_id: int, task_id: int, kind: str
) -> None:
    conn.execute(
        "DELETE FROM calendar_events WHERE user_id = ? AND task_id = ? AND kind = ?",
        (user_id, task_id, kind),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Sync state
# ---------------------------------------------------------------------------


def record_sync_start(conn: sqlite3.Connection, *, user_id: int, source: str) -> None:
    now = now_iso()
    conn.execute(
        """INSERT INTO sync_state (user_id, source, last_synced_at, status)
           VALUES (?, ?, ?, 'RUNNING')
           ON CONFLICT(user_id, source) DO UPDATE
             SET last_synced_at = excluded.last_synced_at, status = 'RUNNING'""",
        (user_id, source, now),
    )
    conn.commit()


def record_sync_success(conn: sqlite3.Connection, *, user_id: int, source: str) -> None:
    now = now_iso()
    conn.execute(
        """UPDATE sync_state SET last_success_at = ?, status = 'OK', last_error = NULL
           WHERE user_id = ? AND source = ?""",
        (now, user_id, source),
    )
    conn.commit()


def get_sync_state(conn: sqlite3.Connection, *, user_id: int, source: str):
    """This account's last sync result for one source (classroom, calendar, ...)."""
    return conn.execute(
        "SELECT status, last_error, last_synced_at, last_success_at FROM sync_state WHERE user_id = ? AND source = ?",
        (user_id, source),
    ).fetchone()


def record_sync_error(conn: sqlite3.Connection, *, user_id: int, source: str, error: str) -> None:
    conn.execute(
        "UPDATE sync_state SET status = 'ERROR', last_error = ? WHERE user_id = ? AND source = ?",
        (error, user_id, source),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# FAST timetable events
# ---------------------------------------------------------------------------


@dataclass
class TimetableUpsertResult:
    event_id: int
    created: bool
    changed_fields: list[str] = field(default_factory=list)


_TIMETABLE_TRACKED_FIELDS = ("day_of_week", "start_time", "end_time", "room", "section", "status")


def get_timetable_event_by_external_id(
    conn: sqlite3.Connection, *, user_id: int, external_id: str
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM timetable_events WHERE user_id = ? AND external_id = ?",
        (user_id, external_id),
    ).fetchone()


def upsert_timetable_event(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    external_id: str,
    course_name: str,
    program: str | None,
    batch_year: str | None,
    enrollment_type: str,
    day_of_week: int,
    occurrence_index: int,
    start_time: str,
    end_time: str,
    room: str | None,
    instructor: str | None,
    section: str | None,
    status: str,
    source_spreadsheet_id: str | None,
    source_sheet_gid: str | None,
    source_sheet_title: str | None,
) -> TimetableUpsertResult:
    """Idempotent by external_id (see schema.sql for how that's derived -
    never row/column position). Re-running a sync with unchanged data
    touches nothing; a genuine change (time, room, section, or a
    cancellation) updates the existing row in place rather than creating a
    new one, so a class moving from one day/room/time to another is a
    single UPDATE, not a delete-then-insert pair."""
    now = now_iso()
    existing = get_timetable_event_by_external_id(conn, user_id=user_id, external_id=external_id)

    if existing is None:
        cur = conn.execute(
            """INSERT INTO timetable_events
               (user_id, external_id, course_name, program, batch_year, enrollment_type,
                day_of_week, occurrence_index, start_time, end_time, room, instructor, section,
                status, source_spreadsheet_id, source_sheet_gid, source_sheet_title,
                last_synced_at, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id, external_id, course_name, program, batch_year, enrollment_type,
                day_of_week, occurrence_index, start_time, end_time, room, instructor, section,
                status, source_spreadsheet_id, source_sheet_gid, source_sheet_title,
                now, now, now,
            ),
        )
        conn.commit()
        return TimetableUpsertResult(event_id=cur.lastrowid, created=True)

    new_values = {
        "day_of_week": day_of_week,
        "start_time": start_time,
        "end_time": end_time,
        "room": room,
        "section": section,
        "status": status,
    }
    changed = [f for f in _TIMETABLE_TRACKED_FIELDS if existing[f] != new_values[f]]

    conn.execute(
        """UPDATE timetable_events
           SET course_name = ?, program = ?, batch_year = ?, enrollment_type = ?, day_of_week = ?,
               occurrence_index = ?, start_time = ?, end_time = ?, room = ?, instructor = ?,
               section = ?, status = ?, source_spreadsheet_id = ?, source_sheet_gid = ?,
               source_sheet_title = ?, last_synced_at = ?, updated_at = ?
           WHERE id = ? AND user_id = ?""",
        (
            course_name, program, batch_year, enrollment_type, day_of_week, occurrence_index,
            start_time, end_time, room, instructor, section, status, source_spreadsheet_id,
            source_sheet_gid, source_sheet_title, now, now, existing["id"], user_id,
        ),
    )
    conn.commit()
    return TimetableUpsertResult(event_id=existing["id"], created=False, changed_fields=changed)


def cancel_timetable_events_missing_from_source(
    conn: sqlite3.Connection, *, user_id: int, seen_external_ids: set[str]
) -> list[int]:
    """A timetable sync that completed a structurally sound scrape (see
    ragra/sync/timetable_sync.py) but no longer sees a previously-known
    class marks it CANCELLED rather than deleting it - history is
    preserved, and a class temporarily missing due to a genuinely malformed
    scrape is never silently lost (callers must only call this after
    confirming the scrape was structurally sound)."""
    rows = conn.execute(
        "SELECT id, external_id FROM timetable_events WHERE user_id = ? AND status != 'CANCELLED'",
        (user_id,),
    ).fetchall()
    cancelled_ids = []
    now = now_iso()
    for row in rows:
        if row["external_id"] not in seen_external_ids:
            conn.execute(
                """UPDATE timetable_events SET status = 'CANCELLED', updated_at = ?
                   WHERE id = ? AND user_id = ?""",
                (now, row["id"], user_id),
            )
            cancelled_ids.append(row["id"])
    if cancelled_ids:
        conn.commit()
    return cancelled_ids


def list_timetable_events(conn: sqlite3.Connection, *, user_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM timetable_events WHERE user_id = ? ORDER BY day_of_week, start_time",
        (user_id,),
    ).fetchall()


# ---------------------------------------------------------------------------
# Tick session diagnostics (short-retention operational log, not app data)
# ---------------------------------------------------------------------------


def record_tick_session(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    started_at: str,
    finished_at: str,
    duration_seconds: float,
    exit_code: int,
    classroom_result: str | None,
    calendar_result: str | None,
    reminders_result: str | None,
    timetable_result: str | None,
    error: str | None,
    class_reminders_result: str | None = None,
) -> int:
    cur = conn.execute(
        """INSERT INTO tick_sessions
           (user_id, started_at, finished_at, duration_seconds, exit_code, classroom_result,
            calendar_result, reminders_result, timetable_result, class_reminders_result, error)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            user_id, started_at, finished_at, duration_seconds, exit_code, classroom_result,
            calendar_result, reminders_result, timetable_result, class_reminders_result, error,
        ),
    )
    conn.commit()
    return cur.lastrowid


def purge_old_tick_sessions(conn: sqlite3.Connection, *, older_than_iso: str) -> int:
    """Deletes tick_sessions rows older than the given cutoff. Called once at
    the start of every tick with a ~48-hour cutoff, so this operational log
    never grows without bound - it never touches any other table.

    ragra:cross-user - deliberately not scoped to one user. Retention is a
    property of the log, not of any account: purging per-user would mean the
    cutoff only ever applied to whichever users the tick happened to visit,
    leaving a deleted user's rows behind forever. It only ever deletes by
    age and returns no row content, so it discloses nothing across
    accounts."""
    cur = conn.execute("DELETE FROM tick_sessions WHERE started_at < ?", (older_than_iso,))
    conn.commit()
    return cur.rowcount


def list_recent_tick_sessions(
    conn: sqlite3.Connection, *, user_id: int, limit: int = 50
) -> list[sqlite3.Row]:
    """This one is user-scoped even though it is only diagnostics: the health
    page renders it, and a tick row carries that user's per-stage error
    strings."""
    return conn.execute(
        "SELECT * FROM tick_sessions WHERE user_id = ? ORDER BY started_at DESC LIMIT ?",
        (user_id, limit),
    ).fetchall()


def pending_work(conn: sqlite3.Connection, *, user_id: int, limit: int = 30) -> list[sqlite3.Row]:
    """Everything this user still has to do: open assignments and personal
    tasks (not announcements or materials), soonest deadline first, tasks with
    no deadline last. Work for another section is left out, the same rule
    that keeps it out of reminders."""
    return conn.execute(
        """SELECT tasks.*, courses.course_code, courses.name AS course_name
           FROM tasks JOIN courses ON courses.id = tasks.course_id
           WHERE tasks.user_id = ?
             AND tasks.source_type NOT IN ('announcement', 'material')
             AND tasks.status NOT IN ('COMPLETED', 'CANCELLED', 'MISSED', 'ARCHIVED')
             AND LOWER(tasks.relevance) NOT IN ('other_section', 'other_audience')
           ORDER BY tasks.actual_deadline IS NULL, tasks.actual_deadline ASC
           LIMIT ?""",
        (user_id, limit),
    ).fetchall()


def user_id_for_whatsapp(conn: sqlite3.Connection, *, number: str) -> int | None:
    """Who owns this WhatsApp number (digits, international form), or None.
    A number belongs to one account: if two ever claim it, nobody is returned,
    so a message is never answered with someone else's coursework.

    ragra:token-scoped - the number IS the lookup key, and an inbound message
    only reaches this after Meta's request signature has been verified."""
    rows = conn.execute(
        "SELECT user_id FROM notification_preferences WHERE whatsapp_to = ? AND whatsapp_enabled = 1",
        (number,),
    ).fetchall()
    return rows[0]["user_id"] if len(rows) == 1 else None


_TELEGRAM_CODE_TTL = timedelta(minutes=30)


def create_telegram_link_code(conn: sqlite3.Connection, *, user_id: int) -> str:
    """A one-time code that, when the bot receives it as "/start <code>", ties
    that Telegram chat to this account. Older unused codes for the same user
    are dropped so only the latest link works."""
    import secrets

    conn.execute("DELETE FROM telegram_link_codes WHERE user_id = ?", (user_id,))
    code = secrets.token_urlsafe(12)
    conn.execute(
        "INSERT INTO telegram_link_codes (code, user_id, created_at) VALUES (?, ?, ?)",
        (code, user_id, now_iso()),
    )
    conn.commit()
    return code


def consume_telegram_link_code(conn: sqlite3.Connection, *, code: str) -> int | None:
    """Spend a link code, returning the account it was minted for, or None if
    it is unknown, expired or already used.

    ragra:token-scoped - the code IS the credential: it is unguessable,
    single-use, short-lived, and was minted for a signed-in user."""
    row = conn.execute(
        "SELECT user_id, created_at FROM telegram_link_codes WHERE code = ?", (code,)
    ).fetchone()
    if row is None:
        return None
    conn.execute("DELETE FROM telegram_link_codes WHERE code = ?", (code,))
    conn.commit()
    try:
        created = datetime.fromisoformat(row["created_at"])
    except ValueError:
        return None
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - created > _TELEGRAM_CODE_TTL:
        return None
    return row["user_id"]


def connect_telegram_chat(conn: sqlite3.Connection, *, user_id: int, chat_id: str) -> None:
    """Store the chat this account's alerts go to, and switch Telegram on.
    A chat belongs to one account: any other account holding it is released."""
    now = now_iso()
    conn.execute(
        "UPDATE notification_preferences SET telegram_chat_id = NULL, telegram_enabled = 0, updated_at = ? "
        "WHERE telegram_chat_id = ? AND user_id != ?",
        (now, chat_id, user_id),
    )
    conn.execute(
        """INSERT INTO notification_preferences
             (user_id, telegram_enabled, telegram_chat_id, created_at, updated_at)
           VALUES (?, 1, ?, ?, ?)
           ON CONFLICT(user_id) DO UPDATE SET
             telegram_enabled = 1, telegram_chat_id = excluded.telegram_chat_id,
             updated_at = excluded.updated_at""",
        (user_id, chat_id, now, now),
    )
    conn.commit()


def disconnect_telegram_chat(conn: sqlite3.Connection, *, user_id: int) -> None:
    conn.execute(
        "UPDATE notification_preferences SET telegram_enabled = 0, telegram_chat_id = NULL, updated_at = ? "
        "WHERE user_id = ?",
        (now_iso(), user_id),
    )
    conn.commit()


def user_id_for_telegram(conn: sqlite3.Connection, *, chat_id: str) -> int | None:
    """Who owns this Telegram chat, or None. A chat belongs to one account; if
    two ever claim it, nobody is returned.

    ragra:token-scoped - the chat id is the lookup key, and an inbound message
    only reaches this after Telegram's webhook secret has been verified."""
    rows = conn.execute(
        "SELECT user_id FROM notification_preferences WHERE telegram_chat_id = ? AND telegram_enabled = 1",
        (chat_id,),
    ).fetchall()
    return rows[0]["user_id"] if len(rows) == 1 else None


# ---------------------------------------------------------------------------
# In-app chat (see ragra/web/app.py /chat)
# ---------------------------------------------------------------------------

_CHAT_KEEP = 200


def add_chat_message(
    conn: sqlite3.Connection,
    *,
    user_id: int,
    role: str,
    text: str,
    link_path: str | None = None,
    next_nag_at: str | None = None,
    repeat_of: int | None = None,
) -> int:
    """Append one message to this account's thread and trim it to the newest
    _CHAT_KEEP so the table cannot grow without bound."""
    cursor = conn.execute(
        "INSERT INTO chat_messages (user_id, role, text, link_path, next_nag_at, repeat_of, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user_id, role, text, link_path, next_nag_at, repeat_of, now_iso()),
    )
    conn.execute(
        "DELETE FROM chat_messages WHERE user_id = ? AND id NOT IN "
        "(SELECT id FROM chat_messages WHERE user_id = ? ORDER BY id DESC LIMIT ?)",
        (user_id, user_id, _CHAT_KEEP),
    )
    conn.commit()
    return cursor.lastrowid


def chat_messages(
    conn: sqlite3.Connection, *, user_id: int, after_id: int = 0, limit: int = 100
) -> list[sqlite3.Row]:
    """Messages newer than after_id, oldest first (the newest `limit` of them)."""
    rows = conn.execute(
        "SELECT * FROM (SELECT * FROM chat_messages WHERE user_id = ? AND id > ? ORDER BY id DESC LIMIT ?) "
        "ORDER BY id",
        (user_id, after_id, limit),
    ).fetchall()
    return rows


def count_chat_alerts(conn: sqlite3.Connection, *, user_id: int, after_id: int) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM chat_messages WHERE user_id = ? AND id > ? AND role = 'alert'",
        (user_id, after_id),
    ).fetchone()[0]


def clear_chat(conn: sqlite3.Connection, *, user_id: int) -> None:
    conn.execute("DELETE FROM chat_messages WHERE user_id = ?", (user_id,))
    conn.commit()


def ack_chat_message(conn: sqlite3.Connection, *, user_id: int, message_id: int) -> bool:
    """The person pressed Received: stop repeating this alert. Returns False
    when the message is not theirs or was already acknowledged."""
    row = conn.execute(
        "SELECT id, repeat_of FROM chat_messages WHERE id = ? AND user_id = ? AND role = 'alert'",
        (message_id, user_id),
    ).fetchone()
    if row is None:
        return False
    root = row["repeat_of"] or row["id"]
    cursor = conn.execute(
        "UPDATE chat_messages SET acked_at = ?, next_nag_at = NULL "
        "WHERE user_id = ? AND (id = ? OR repeat_of = ?) AND acked_at IS NULL",
        (now_iso(), user_id, root, root),
    )
    conn.commit()
    return cursor.rowcount > 0


def ack_all_chat_alerts(conn: sqlite3.Connection, *, user_id: int) -> int:
    cursor = conn.execute(
        "UPDATE chat_messages SET acked_at = ?, next_nag_at = NULL "
        "WHERE user_id = ? AND role = 'alert' AND acked_at IS NULL",
        (now_iso(), user_id),
    )
    conn.commit()
    return cursor.rowcount


def due_nags(conn: sqlite3.Connection, *, user_id: int, now: str, limit: int = 20) -> list[sqlite3.Row]:
    """Unacknowledged alerts whose next repeat is due."""
    return conn.execute(
        "SELECT * FROM chat_messages WHERE user_id = ? AND role = 'alert' AND acked_at IS NULL "
        "AND next_nag_at IS NOT NULL AND next_nag_at <= ? ORDER BY id LIMIT ?",
        (user_id, now, limit),
    ).fetchall()


def bump_nag(conn: sqlite3.Connection, *, user_id: int, message_id: int, next_at: str) -> None:
    conn.execute(
        "UPDATE chat_messages SET nag_count = nag_count + 1, next_nag_at = ? WHERE id = ? AND user_id = ?",
        (next_at, message_id, user_id),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Feedback from the Contact us page (migration 0034)
# ---------------------------------------------------------------------------

FEEDBACK_KINDS = ("suggestion", "bug", "praise", "question")
FEEDBACK_MAX_PER_HOUR = 5


def recent_feedback_count(conn: sqlite3.Connection, *, user_id: int, since_iso: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM feedback WHERE user_id = ? AND created_at >= ?", (user_id, since_iso)
    ).fetchone()
    return int(row["n"])


def add_feedback(
    conn: sqlite3.Connection, *, user_id: int, kind: str, rating: int | None, message: str
) -> int:
    cursor = conn.execute(
        "INSERT INTO feedback (user_id, kind, rating, message, created_at) VALUES (?, ?, ?, ?, ?)",
        (user_id, kind, rating, message, now_iso()),
    )
    conn.commit()
    return int(cursor.lastrowid)


def all_feedback(conn: sqlite3.Connection, *, limit: int = 200) -> list[sqlite3.Row]:
    """Every account's feedback, newest first.

    ragra:cross-user - deliberately not scoped to one user: this feeds the
    owner-only feedback inbox (the route returns 404 for everyone else).
    """
    return conn.execute(
        """SELECT feedback.*, users.display_name, users.email
           FROM feedback JOIN users ON users.id = feedback.user_id
           ORDER BY feedback.id DESC LIMIT ?""",
        (limit,),
    ).fetchall()


def get_feedback(conn: sqlite3.Connection, *, user_id: int, feedback_id: int) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM feedback WHERE id = ? AND user_id = ?", (feedback_id, user_id)
    ).fetchone()


def mark_feedback_emailed(
    conn: sqlite3.Connection, *, user_id: int, feedback_id: int, emailed: bool, note: str | None
) -> None:
    """Record what happened when the team was emailed about this feedback."""
    conn.execute(
        "UPDATE feedback SET emailed_at = ?, email_note = ? WHERE id = ? AND user_id = ?",
        (now_iso() if emailed else None, note, feedback_id, user_id),
    )
    conn.commit()


# --- Web Push subscriptions ------------------------------------------------

def save_push_subscription(
    conn: sqlite3.Connection, *, user_id: int, endpoint: str, p256dh: str, auth: str
) -> None:
    """Remember a browser that allowed notifications. Re-allowing from the same
    browser (same endpoint) just refreshes the keys and reassigns the owner."""
    conn.execute(
        """INSERT INTO push_subscriptions (user_id, endpoint, p256dh, auth, created_at)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(endpoint) DO UPDATE SET
             user_id = excluded.user_id, p256dh = excluded.p256dh, auth = excluded.auth""",
        (user_id, endpoint, p256dh, auth, now_iso()),
    )
    conn.commit()


def push_subscriptions(conn: sqlite3.Connection, *, user_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT endpoint, p256dh, auth FROM push_subscriptions WHERE user_id = ? ORDER BY id",
        (user_id,),
    ).fetchall()


def delete_push_subscription(conn: sqlite3.Connection, *, endpoint: str, user_id: int | None = None) -> None:
    if user_id is None:
        conn.execute("DELETE FROM push_subscriptions WHERE endpoint = ?", (endpoint,))
    else:
        conn.execute(
            "DELETE FROM push_subscriptions WHERE endpoint = ? AND user_id = ?", (endpoint, user_id)
        )
    conn.commit()
