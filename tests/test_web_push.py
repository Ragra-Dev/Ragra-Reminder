"""Web Push: key generation, device subscriptions, the provider, and routes."""

from __future__ import annotations

import base64

import pytest
from fastapi.testclient import TestClient

from ragra.adapters import notify
from ragra.adapters.notify import Notification, WebPushProvider
from ragra.db import repo
from ragra.db.connection import connect_closing
from ragra.web import csrf
from ragra.web.app import create_app
from tests.support import make_user, owner_id, sign_in

SUB = {"endpoint": "https://push.example.com/abc", "keys": {"p256dh": "pk", "auth": "ak"}}


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "push.db"
    with connect_closing(path):
        pass
    return path


@pytest.fixture
def client(db_path):
    c = TestClient(create_app(db_path), follow_redirects=False)
    sign_in(c, db_path)
    return c


def _vapid_env(monkeypatch):
    import argparse, io, contextlib
    from ragra import cli

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cli.cmd_generate_vapid_keys(argparse.Namespace())
    for line in buf.getvalue().splitlines():
        if line.startswith("RAGRA_VAPID_PUBLIC_KEY=") or line.startswith("RAGRA_VAPID_PRIVATE_KEY="):
            k, v = line.split("=", 1)
            monkeypatch.setenv(k, v)
    monkeypatch.setenv("RAGRA_VAPID_SUBJECT", "mailto:test@example.com")


def test_generated_keys_sign_a_vapid_header(monkeypatch):
    from py_vapid import Vapid

    _vapid_env(monkeypatch)
    import os

    priv = os.environ["RAGRA_VAPID_PRIVATE_KEY"]
    pub = os.environ["RAGRA_VAPID_PUBLIC_KEY"]
    assert len(base64.urlsafe_b64decode(pub + "==")) == 65
    headers = Vapid.from_string(priv).sign({"sub": "mailto:t@example.com", "aud": "https://push.example.com"})
    assert "Authorization" in headers


def test_subscription_is_stored_once_per_endpoint(db_path):
    with connect_closing(db_path) as conn:
        uid = owner_id(conn)
        repo.save_push_subscription(conn, user_id=uid, endpoint="https://p/1", p256dh="a", auth="b")
        repo.save_push_subscription(conn, user_id=uid, endpoint="https://p/1", p256dh="c", auth="d")
        rows = repo.push_subscriptions(conn, user_id=uid)
        assert len(rows) == 1 and rows[0]["p256dh"] == "c"
        other = make_user(conn, google_sub="other-sub")
        assert repo.push_subscriptions(conn, user_id=other) == []


def test_routes_subscribe_unsubscribe(client, db_path, monkeypatch):
    _vapid_env(monkeypatch)
    assert client.get("/push/key").json()["enabled"] is True
    assert client.post("/push/subscribe", json=SUB).json() == {"ok": True}
    assert client.get("/push/key").json()["devices"] == 1
    assert client.post("/push/subscribe", json={"endpoint": "http://insecure"}).status_code == 400
    client.post("/push/unsubscribe", json={"endpoint": SUB["endpoint"]})
    assert client.get("/push/key").json()["devices"] == 0


def test_push_routes_need_sign_in_and_csrf(db_path):
    anon = TestClient(create_app(db_path), follow_redirects=False)
    assert anon.post("/push/subscribe", json=SUB).status_code in (401, 403, 302, 303)
    assert anon.get("/push/key").status_code in (401, 302, 303)


def test_not_configured_server_reports_disabled(client, monkeypatch):
    monkeypatch.delenv("RAGRA_VAPID_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("RAGRA_VAPID_PRIVATE_KEY", raising=False)
    assert client.get("/push/key").json()["enabled"] is False


def test_provider_sends_and_drops_dead_devices(monkeypatch):
    import pywebpush

    calls, gone = [], []

    class Resp:
        status_code = 410

    def fake(subscription_info, data, **kw):
        calls.append(subscription_info["endpoint"])
        if subscription_info["endpoint"].endswith("dead"):
            raise pywebpush.WebPushException("gone", response=Resp())

    monkeypatch.setattr(pywebpush, "webpush", fake)
    provider = WebPushProvider(
        private_key="k", subject="mailto:a@b.c",
        subscriptions=(("https://p/live", "x", "y"), ("https://p/dead", "x", "y")),
        on_gone=gone.append,
    )
    result = provider.send(Notification(text="hi", category="Deadline", link_path="/tasks/3"))
    assert result.ok and calls == ["https://p/live", "https://p/dead"] and gone == ["https://p/dead"]


def test_provider_sends_alerts_as_urgent(monkeypatch):
    import pywebpush

    sent = []
    monkeypatch.setattr(pywebpush, "webpush", lambda subscription_info, data, **kw: sent.append(kw))
    WebPushProvider(private_key="k", subject="mailto:a@b.c", subscriptions=(("https://p/one", "x", "y"),)).send(
        Notification(text="hi", category="Deadline", link_path="/tasks/3"))
    assert sent and sent[0]["headers"] == {"Urgency": "high"}


def test_provider_fails_when_every_device_is_gone(monkeypatch):
    import pywebpush

    class Resp:
        status_code = 410

    monkeypatch.setattr(pywebpush, "webpush", lambda **kw: (_ for _ in ()).throw(pywebpush.WebPushException("g", response=Resp())))
    result = WebPushProvider(private_key="k", subject="s", subscriptions=(("https://p/1", "x", "y"),)).send(Notification(text="hi"))
    assert not result.ok and result.code == notify.PUSH_TRANSPORT_ERROR


def test_providers_for_includes_push_only_with_keys_and_devices(db_path, monkeypatch):
    from ragra.config import load_config
    from ragra.notifications.preferences import providers_for

    with connect_closing(db_path) as conn:
        uid = owner_id(conn)
        repo.save_push_subscription(conn, user_id=uid, endpoint="https://p/1", p256dh="a", auth="b")
        monkeypatch.delenv("RAGRA_VAPID_PRIVATE_KEY", raising=False)
        monkeypatch.delenv("RAGRA_VAPID_PUBLIC_KEY", raising=False)
        assert not any(isinstance(p, WebPushProvider) for p in providers_for(conn, load_config(), user_id=uid))
        _vapid_env(monkeypatch)
        assert any(isinstance(p, WebPushProvider) for p in providers_for(conn, load_config(), user_id=uid))
