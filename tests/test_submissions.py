"""Classroom decides what is handed in, and old work stays out of the way."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from ragra.adapters import user_clients
from ragra.db import repo
from ragra.db.connection import connect_closing
from ragra.sync.calendar_sync import sync_all_task_events
from ragra.sync.classroom_sync import sync_classroom
from ragra.web.app import create_app

from tests.support import make_user, owner_id, sign_in

NOW = datetime.now(timezone.utc)
stamp = lambda days: (NOW + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def work(item_id, due_in):
    due = NOW + timedelta(days=due_in)
    return {"id": item_id, "title": f"Work {item_id}", "creationTime": stamp(-40), "updateTime": stamp(-40),
            "alternateLink": "https://classroom.google.com/x",
            "dueDate": {"year": due.year, "month": due.month, "day": due.day},
            "dueTime": {"hours": due.hour, "minutes": due.minute}}


def handed_in(item_id, state="TURNED_IN", days=-1):
    return {"courseWorkId": item_id, "state": state, "updateTime": stamp(0),
            "submissionHistory": [{"stateHistory": {"state": "TURNED_IN", "stateTimestamp": stamp(days)}}]}


class Classroom:
    def __init__(self, items, submissions=(), news=()):
        self.items, self.submissions, self.news = items, list(submissions), list(news)

    def list_courses(self):
        return [{"id": "c1", "name": "Data Structures", "courseState": "ACTIVE"}]

    def list_course_work(self, course_id):
        return self.items

    def list_submissions(self, course_id, course_work_id="-"):
        if isinstance(self.submissions, Exception):
            raise self.submissions
        return [s for s in self.submissions if course_work_id in ("-", s["courseWorkId"])]

    def list_announcements(self, course_id):
        return self.news

    def list_course_materials(self, course_id):
        return []


def status(conn, item_id):
    return conn.execute("SELECT status FROM tasks WHERE external_id = ?", (item_id,)).fetchone()[0]


def pending(conn, item_id):
    return conn.execute(
        """SELECT COUNT(*) FROM reminders JOIN tasks ON tasks.id = reminders.task_id
           WHERE tasks.external_id = ? AND reminders.status = 'PENDING'""", (item_id,)).fetchone()[0]


def test_handed_in_work_is_done_and_the_rest_keeps_its_reminders(conn):
    user = owner_id(conn)
    client = Classroom([work("in", 5), work("open", 5), work("marked", 5)],
                       [handed_in("in"), {"courseWorkId": "open", "state": "CREATED"}, handed_in("marked", "RETURNED")])
    summary = sync_classroom(conn, client, user_id=user)
    assert summary.errors == [] and summary.tasks_handed_in == 2
    assert [status(conn, i) for i in ("in", "open", "marked")] == ["COMPLETED", "ACTION_REQUIRED", "COMPLETED"]
    assert pending(conn, "in") == 0 and pending(conn, "open") > 0
    assert sync_classroom(conn, client, user_id=user).tasks_handed_in == 0

    client.submissions = [{"courseWorkId": "in", "state": "RECLAIMED_BY_STUDENT"}]
    sync_classroom(conn, client, user_id=user)
    assert status(conn, "in") == "ACTION_REQUIRED" and pending(conn, "in") > 0


def test_missed_work_handed_in_late_becomes_done_on_the_day_it_was_handed_in(conn):
    user = owner_id(conn)
    client = Classroom([work("late", -20)])
    sync_classroom(conn, client, user_id=user)
    assert status(conn, "late") == "MISSED"
    client.submissions = [handed_in("late", days=-15)]
    sync_classroom(conn, client, user_id=user)
    assert status(conn, "late") == "COMPLETED"
    done = conn.execute("SELECT completed_at FROM tasks").fetchone()[0]
    assert done[:10] == stamp(-15)[:10]


def test_a_failed_check_changes_nothing_and_is_reported(conn):
    client = Classroom([work("open", 5)])
    client.submissions = RuntimeError("refused")
    summary = sync_classroom(conn, client, user_id=owner_id(conn))
    assert status(conn, "open") == "ACTION_REQUIRED"
    assert any("submission check failed" in e for e in summary.errors)


def test_only_what_is_live_at_connect_is_listed(conn):
    user = owner_id(conn)
    post = lambda i, days: {"id": i, "text": i, "creationTime": stamp(days), "updateTime": stamp(days)}
    sync_classroom(conn, Classroom([work("old", -30), work("live", 5)], news=[post("old news", -30), post("fresh", -2)]),
                   user_id=user)
    assert repo.missed_tasks(conn, user_id=user) == [] and repo.count_missed_tasks(conn, user_id=user) == 0
    assert [t["external_id"] for t in repo.missed_tasks(conn, user_id=user, include_past=True)] == ["old"]
    assert [a["external_id"] for a in repo.open_announcements(conn, user_id=user)] == ["fresh"]
    assert len(repo.open_announcements(conn, user_id=user, include_past=True)) == 2

    # Work that passes its deadline after connecting is really missed.
    conn.execute("UPDATE tasks SET created_at = ? WHERE external_id = 'old'", (stamp(-35),))
    assert repo.count_missed_tasks(conn, user_id=user) == 1

    class Calendar:
        made = []

        def create_event(self, calendar_id, body):
            self.made.append(body["summary"])
            return {"id": str(len(self.made))}

    conn.execute("UPDATE tasks SET created_at = ? WHERE external_id = 'old'", (stamp(0),))
    sync_all_task_events(conn, Calendar(), user_id=user, calendar_id="primary")
    assert Calendar.made == ["Data Structures: Work live"]


@pytest.fixture
def web(tmp_path, monkeypatch):
    db = tmp_path / "check.db"
    classroom = Classroom([work("w", 5), work("old", -30)])
    with connect_closing(db) as conn:
        sync_classroom(conn, classroom, user_id=owner_id(conn))
        task_id = conn.execute("SELECT id FROM tasks WHERE external_id = 'w'").fetchone()[0]
    monkeypatch.setattr(user_clients, "classroom_client_for", lambda *a, **k: classroom)
    client = TestClient(create_app(db), client=("127.0.0.1", 5000), base_url="http://127.0.0.1")
    from ragra.web import csrf

    client.get("/")
    token = csrf.token_for(csrf.session_token_from(type("R", (), {"cookies": client.cookies})()))
    client.headers[csrf.HEADER_NAME] = token
    return client, classroom, task_id, db


def test_check_button_asks_classroom(web):
    client, classroom, task_id, _ = web
    assert "Check submission" in client.get("/").text
    page = client.get(f"/tasks/{task_id}").text
    assert "Check submission" in page and "Mark as done" not in page

    page = client.post(f"/tasks/{task_id}/check").text
    assert "Not handed in on Classroom yet, so reminders stay on" in page and "Open in Classroom" in page

    classroom.submissions = [handed_in("w")]
    page = client.post(f"/tasks/{task_id}/check").text
    assert "Classroom shows this as handed in" in page and "Check submission" not in page


def test_a_tap_counts_only_when_classroom_cannot_be_read(web):
    client, classroom, task_id, _ = web
    classroom.submissions = RuntimeError("offline")
    page = client.post(f"/tasks/{task_id}/check").text
    assert "could not read this from Classroom" in page and "Mark as done" in page


def test_check_is_only_for_your_own_classroom_work(web):
    client, _, _, db = web
    with connect_closing(db) as conn:
        other = make_user(conn, google_sub="other")
        sync_classroom(conn, Classroom([work("theirs", 5)]), user_id=other)
        theirs = conn.execute("SELECT id FROM tasks WHERE user_id = ?", (other,)).fetchone()[0]
        mine = conn.execute("SELECT user_id FROM tasks WHERE user_id != ?", (other,)).fetchone()[0]
        manual = repo.create_manual_task(conn, user_id=mine, title="Buy a pen")
    sign_in(client, db, user_id=mine)
    assert client.post(f"/tasks/{theirs}/check").status_code == 404
    manual = getattr(manual, "task_id", manual)
    assert client.post(f"/tasks/{manual}/check").status_code == 404
    assert "Mark as done" in client.get(f"/tasks/{manual}").text


def test_older_work_is_one_link_away(web):
    client = web[0]
    page = client.get("/missed").text
    assert "Work old" not in page and 'href="/missed?all=1"' in page
    assert "Work old" in client.get("/missed?all=1").text
