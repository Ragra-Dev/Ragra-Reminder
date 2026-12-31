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


IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
ANDROID = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15"


def test_device_type_is_read_from_the_browser():
    got = [visits.device_type(ua) for ua in (IPHONE, ANDROID, WINDOWS, MAC, "Mozilla/5.0 (X11; Linux x86_64)", "curl/8", None)]
    assert got == ["iPhone", "Android", "Windows", "Mac", "Linux", "Other", "Other"]


def test_devices_count_people_not_visits(conn):
    a = make_user(conn, google_sub="a")
    b = make_user(conn, google_sub="b")
    for device in ("Android", "Android", "Windows"):
        visits.record(conn, user_id=a, device=device, now=NOW)
    visits.record(conn, user_id=b, device="Android", now=NOW - timedelta(days=5))
    visits.record(conn, user_id=b, device="iPhone", now=NOW - timedelta(days=40))
    assert visits.summary(conn, now=NOW)["devices"] == [
        {"device": "Android", "people": 2}, {"device": "Windows", "people": 1},
    ]


def test_opening_a_page_saves_only_the_device_type(tmp_path):
    c = _app_client(tmp_path)
    c.get("/contact", headers={"User-Agent": IPHONE})
    c.get("/contact", headers={"User-Agent": WINDOWS})
    with connect_closing(c.db_path) as conn:
        assert sorted(r["device"] for r in conn.execute("SELECT * FROM user_devices")) == ["Windows", "iPhone"]
    privacy = c.get("/privacy").text
    assert "type of device" in privacy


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
    assert "Devices, last 30 days" in page.text
