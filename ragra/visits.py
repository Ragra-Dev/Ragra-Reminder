"""Who uses Ragra: one row per person per day, and the owner's summary of it."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ragra.tz import to_local, utc_iso


# First match wins: Android also says "Linux", and an iPhone also says "Mac OS X".
_DEVICES = (
    ("iphone", "iPhone"), ("ipod", "iPhone"), ("ipad", "iPad"), ("android", "Android"),
    ("windows", "Windows"), ("macintosh", "Mac"), ("cros", "Chromebook"), ("linux", "Linux"),
)


def device_type(user_agent: str | None) -> str:
    """The kind of device, and nothing else, from a browser's User-Agent. Most
    iPads call themselves a Macintosh, so they count as Mac."""
    text = (user_agent or "").lower()
    return next((name for word, name in _DEVICES if word in text), "Other")


def record(conn, *, user_id: int, device: str = "Other", now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    conn.execute(
        """INSERT INTO user_devices (user_id, device, last_day) VALUES (?, ?, ?)
           ON CONFLICT(user_id, device) DO UPDATE SET last_day = excluded.last_day""",
        (user_id, device, to_local(now).date().isoformat()),
    )
    conn.execute(
        """INSERT INTO user_visits (user_id, day, pages, last_at) VALUES (?, ?, 1, ?)
           ON CONFLICT(user_id, day) DO UPDATE SET
             pages = user_visits.pages + 1, last_at = excluded.last_at""",
        (user_id, to_local(now).date().isoformat(), utc_iso(now)),
    )
    conn.commit()


def summary(conn, *, now: datetime | None = None) -> dict:
    """ragra:cross-user - counts everyone, for the owner-only Users page (the
    route is a 404 for anyone else)."""
    now = now or datetime.now(timezone.utc)
    today = to_local(now).date()
    since = lambda days: (today - timedelta(days=days - 1)).isoformat()

    people = [dict(r) for r in conn.execute(
        """SELECT users.id, users.display_name, users.email, users.created_at,
                  MAX(user_visits.last_at) AS last_at, MAX(user_visits.day) AS last_day,
                  COUNT(CASE WHEN user_visits.day >= ? THEN 1 END) AS days_30
           FROM users LEFT JOIN user_visits ON user_visits.user_id = users.id
           WHERE users.google_sub IS NOT NULL
           GROUP BY users.id, users.display_name, users.email, users.created_at""",
        (since(30),),
    ).fetchall()]
    people.sort(key=lambda p: p["last_at"] or "", reverse=True)

    devices = [dict(r) for r in conn.execute(
        """SELECT device, COUNT(*) AS people FROM user_devices WHERE last_day >= ?
           GROUP BY device ORDER BY people DESC, device""",
        (since(30),),
    ).fetchall()]

    visited = lambda days: sum((p["last_day"] or "") >= since(days) for p in people)
    week_ago = utc_iso(now - timedelta(days=7))
    return {
        "people": people, "devices": devices, "total": len(people),
        "today": visited(1), "week": visited(7), "month": visited(30),
        "new_week": sum(p["created_at"] >= week_ago for p in people),
    }
