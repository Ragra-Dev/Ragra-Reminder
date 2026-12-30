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


def test_phone_bar_has_home_in_the_middle_and_chat_in_the_menu(tmp_path):
    bar = _client(tmp_path).get("/tasks").text.split('<nav class="hm-nav')[1].split("</nav>")[0]
    places, menu = bar.split("<details")
    order = [places.index(f'href="{path}"') for path in ("/tasks", "/deadlines", "/", "/account")]
    assert order == sorted(order)
    assert 'href="/chat"' not in places and 'href="/chat"' in menu
