"""Undo after "Mark as done", and the home page's quick add."""
from __future__ import annotations

from ragra.db import repo
from ragra.db.connection import connect

from tests.test_web_dashboard import client, owner_id  # noqa: F401  (shared fixtures)


def _status(path, task_id):
    conn = connect(path)
    status = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()["status"]
    conn.close()
    return status


def test_done_offers_undo_and_undo_reopens_the_task(client):
    client.post(f"/tasks/{client.task_id}/complete", follow_redirects=False)
    assert _status(client.db_path, client.task_id) == "COMPLETED"
    assert f'action="/tasks/{client.task_id}/undo"' in client.get("/").text

    client.post(f"/tasks/{client.task_id}/undo", follow_redirects=False)
    assert _status(client.db_path, client.task_id) == "ACTION_REQUIRED"


def test_undo_leaves_a_task_that_is_not_done_alone(client):
    before = _status(client.db_path, client.task_id)
    conn = connect(client.db_path)
    repo.reopen_completed_task(conn, user_id=owner_id(conn), task_id=client.task_id)
    conn.close()
    assert _status(client.db_path, client.task_id) == before


def test_own_task_page_offers_edit_and_remove(client):
    token = client.get("/account").text.split('name="csrf_token" value="')[1].split('"')[0]
    client.post("/tasks/new", data={"title": "My own task", "csrf_token": token})
    conn = connect(client.db_path)
    task_id = conn.execute("SELECT id FROM tasks WHERE title = 'My own task'").fetchone()["id"]
    conn.close()
    html = client.get(f"/tasks/{task_id}").text
    assert f'action="/tasks/{task_id}/edit"' in html
    assert f'action="/tasks/{task_id}/cancel"' in html
