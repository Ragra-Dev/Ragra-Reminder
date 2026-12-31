"""Only the current design is ever shown: never an older layer, never a stored page."""

import re

from fastapi.testclient import TestClient

from ragra.web.app import create_app


def _client(tmp_path):
    return TestClient(create_app(tmp_path / "design.db"), client=("127.0.0.1", 5000), base_url="http://127.0.0.1")


def test_nothing_waits_on_the_network_before_the_final_style(tmp_path):
    client = _client(tmp_path)
    for path in ("/", "/tasks", "/deadlines", "/account", "/flex", "/contact", "/chat", "/overview"):
        html = client.get(path).text
        hidden = html.index("body { visibility: hidden; }")
        shown = html.index("html body { visibility: visible; }")
        between = html[hidden:shown]
        assert "<script src=" not in between, path
        for link in re.findall(r'<link[^>]*rel="stylesheet"[^>]*>', html):
            assert 'media="print"' in link, (path, link)
        assert 'class="dock"' not in html, path


def test_browsers_do_not_keep_copies_of_pages(tmp_path):
    client = _client(tmp_path)
    for path in ("/", "/tasks", "/welcome", "/privacy"):
        assert "no-store" in client.get(path).headers["cache-control"], path
    assert "no-store" not in client.get("/static/icons/icon-192.png").headers["cache-control"]


def test_pages_are_sent_small_and_in_one_piece(tmp_path):
    client = _client(tmp_path)
    page = client.get("/tasks", headers={"Accept-Encoding": "gzip"})
    assert page.headers["content-encoding"] == "gzip"
    assert int(page.headers["content-length"]) < len(page.content) / 3
    assert "window.ragraPoll = function" in page.text
    assert "<script src=" not in page.text
    assert "content-encoding" not in client.get("/tasks", headers={"Accept-Encoding": "identity"}).headers


def test_phone_bar_has_the_menu_in_the_middle_with_chat_inside(tmp_path):
    bar = _client(tmp_path).get("/tasks").text.split('<nav class="hm-nav')[1].split("</nav>")[0]
    left, rest = bar.split("<details")
    menu, right = rest.split("</details>")
    assert left.index('href="/"') < left.index('href="/tasks"')
    assert right.index('href="/deadlines"') < right.index('href="/account"')
    assert 'href="/chat"' in menu and 'href="/chat"' not in left + right


def test_profile_is_short_groups_and_keeps_owner_only_settings_away_from_others(tmp_path):
    from ragra.db.connection import connect_closing
    from tests.support import make_user, sign_in

    db = tmp_path / "design.db"
    client = TestClient(create_app(db))
    with connect_closing(db) as conn:
        uid = make_user(conn, google_sub="profile-reader", display_name="Student")
    sign_in(client, db, user_id=uid)
    html = client.get("/account").text
    assert re.findall(r'<h2 id="[^"]*">([^<]+)</h2>', html.split("<main")[1]) == ["Google", "Alerts", "My classes", "More"]
    assert "Hermes target" not in html and 'href="/users"' not in html
    assert "<details open" not in html


def test_home_counts_work_that_is_overdue_but_not_yet_marked_missed(tmp_path):
    from datetime import datetime, timedelta, timezone

    from ragra.db import repo
    from ragra.db.connection import connect_closing

    client = _client(tmp_path)
    with connect_closing(tmp_path / "design.db") as conn:
        uid = repo.unlinked_user_id(conn)
        course = repo.upsert_course(conn, user_id=uid, external_id="c", name="OOP", section=None, teacher=None,
                                    course_code="CS1004", state="ACTIVE")
        repo.upsert_task_from_source(
            conn, user_id=uid, course_id=course, source_type="coursework", external_id="late", title="Late lab",
            description=None, link=None, kind="ACTIONABLE",
            actual_deadline=(datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
            source_published_at=None, source_updated_at=None)
        conn.commit()
    tile = client.get("/").text.split("hm-tile bad")[1].split("</a>")[0]
    assert "<b>1</b>" in tile and 'href="/deadlines"' in tile


def test_profile_offers_sign_out_with_a_question_and_deletion_stays_reachable(tmp_path):
    client = _client(tmp_path)
    more = client.get("/account").text.split('id="settings"')[1].split("</section>")[0]
    assert 'action="/logout"' in more and "/account/delete" not in more
    for path in ("/account", "/tasks", "/chat"):
        assert client.get(path).text.count('<dialog id="ask-out"') == 1, path
    for path in ("/privacy", "/help"):                       # the privacy policy promises it
        assert 'href="/account/delete"' in client.get(path).text, path
