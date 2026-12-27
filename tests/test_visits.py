"""The owner's Users page: who is counted, and who may look."""

from datetime import datetime, timedelta, timezone

from ragra import visits
from ragra.db.connection import connect_closing

from tests.support import make_user, owner_id
from tests.test_contact import _app_client

NOW = datetime(2026, 12, 28, 20, 0, tzinfo=timezone.utc)  # already the 29th on campus


def _rows(client):
    with connect_closing(client.db_path) as conn:
        return [tuple(r) for r in conn.execute("SELECT user_id, pages FROM user_visits").fetchall()]


def test_summary_counts_people_not_page_views(conn):
    a = make_user(conn, google_sub="a", display_name="Alice")
    b = make_user(conn, google_sub="b", display_name="Bea")
    make_user(conn, google_sub="c", display_name="Never came")
    visits.record(conn, user_id=a, now=NOW)
    visits.record(conn, user_id=a, now=NOW)
    visits.record(conn, user_id=b, now=NOW - timedelta(days=3))
    visits.record(conn, user_id=b, now=NOW - timedelta(days=20))

    got = visits.summary(conn, now=NOW)
    assert (got["total"], got["today"], got["week"], got["month"]) == (3, 1, 2, 2)
    assert [p["display_name"] for p in got["people"]] == ["Alice", "Bea", "Never came"]
    assert got["people"][1]["days_30"] == 2
    # Midnight on campus, not UTC, starts the next day.
    assert conn.execute("SELECT MAX(day) FROM user_visits").fetchone()[0] == "2026-12-29"


def test_only_opened_pages_count(tmp_path):
    c = _app_client(tmp_path)
    c.get("/contact")
    c.get("/contact")
    c.get("/chat/unread")
    c.get("/healthz")
    c.get("/contact", headers={"Sec-Purpose": "prefetch"})
    c.get("/contact", headers={"Sec-Fetch-Dest": "empty"})
    assert [pages for _, pages in _rows(c)] == [2]
    c.cookies.clear()
    c.get("/welcome")
    assert [pages for _, pages in _rows(c)] == [2]


def test_only_the_owner_sees_the_page(tmp_path):
    other = _app_client(tmp_path)
    assert other.get("/users").status_code == 404
    assert 'href="/users"' not in other.get("/account").text

    (tmp_path / "o").mkdir()
    owner = _app_client(tmp_path / "o", owner_email="owner@example.com")
    with connect_closing(owner.db_path) as conn:
        conn.execute("UPDATE users SET google_sub = 'me', display_name = 'The Owner' WHERE id = ?", (owner_id(conn),))
        conn.commit()
    assert 'href="/users"' in owner.get("/account").text
    page = owner.get("/users")
    assert page.status_code == 200 and "The Owner" in page.text
