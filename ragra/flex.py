"""Student Flex: read the marks and transcript pages, and say what changed.

The phone app sends the two pages' HTML. Only what is parsed here is stored.
The page structure relied on:

* marks - one `div.tab-pane` per course, inside it one `div id="<course>-<type>"`
  per assessment type, with `tr.calculationrow` rows;
* transcript - one `div.col-md-6` per semester holding a table of
  code, course, section, credit hours, grade, points.

A page that does not match returns None, so old data is kept rather than
replaced with nothing.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_MINUTES = 10
_NO_VALUE = {"", "-", "--"}


class _Node:
    def __init__(self, tag: str, attrs: dict[str, str]):
        self.tag = tag
        self.attrs = attrs
        self.children: list = []

    def walk(self):
        stack = [self]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed([c for c in node.children if isinstance(c, _Node)]))

    def text(self) -> str:
        parts, stack = [], [self]
        while stack:
            node = stack.pop()
            if isinstance(node, str):
                parts.append(node)
            elif node.tag not in ("script", "style"):
                stack.extend(reversed(node.children))
        return " ".join("".join(parts).split())

    def has_class(self, name: str) -> bool:
        return name in self.attrs.get("class", "").split()


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("root", {})
        self.open = [self.root]

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, {name: value or "" for name, value in attrs})
        self.open[-1].children.append(node)
        if tag not in _VOID:
            self.open.append(node)

    def handle_endtag(self, tag):
        for index in range(len(self.open) - 1, 0, -1):
            if self.open[index].tag == tag:
                del self.open[index:]
                return

    def handle_data(self, data):
        self.open[-1].children.append(data)


def _tree(html: str) -> _Node:
    parser = _Tree()
    parser.feed(html)
    parser.close()
    return parser.root


def _first_text(node: _Node, class_name: str) -> str:
    return next((n.text() for n in node.walk() if n.has_class(class_name)), "")


def parse_marks(html: str) -> list[dict] | None:
    """[{course, items: [{type, name, obtained, total, weight, average, min, max}]}]"""
    root = _tree(html or "")
    names = {
        n.attrs["href"][1:]: n.text()
        for n in root.walk()
        if n.tag == "a" and n.attrs.get("href", "").startswith("#") and n.text()
    }
    courses, found_section = [], False
    for pane in root.walk():
        pane_id = pane.attrs.get("id")
        if not (pane_id and pane.has_class("tab-pane")):
            continue
        items, seen, used = [], set(), {}
        for section in pane.walk():
            section_id = section.attrs.get("id", "")
            if not section_id.startswith(pane_id + "-") or section_id.endswith("Grand_Total_Marks"):
                continue
            found_section = True
            kind = section_id[len(pane_id) + 1:].replace("_", " ").strip()
            for row in section.walk():
                if row.tag != "tr" or not row.has_class("calculationrow") or id(row) in seen:
                    continue
                seen.add(id(row))
                cells = [c for c in row.children if isinstance(c, _Node) and c.tag == "td"]
                name = (cells[0].text() if cells else "") or str(len(items) + 1)
                used[(kind, name)] = used.get((kind, name), 0) + 1
                if used[(kind, name)] > 1:
                    name = f"{name} ({used[(kind, name)]})"
                items.append({
                    "type": kind,
                    "name": name,
                    "obtained": _first_text(row, "ObtMarks"),
                    "total": _first_text(row, "GrandTotal"),
                    "weight": _first_text(row, "weightage"),
                    "average": _first_text(row, "AverageMarks"),
                    "min": _first_text(row, "MinMarks"),
                    "max": _first_text(row, "MaxMarks"),
                })
        heading = next((n.text() for n in pane.walk() if n.tag in ("h3", "h4", "h5") and n.text()), "")
        courses.append({"course": names.get(pane_id) or heading or pane_id, "items": items})
    return courses if found_section else None


def parse_transcript(html: str) -> list[dict] | None:
    """[{semester, summary, courses: [{code, name, credits, grade, points}]}]"""
    semesters = []
    for block in _tree(html or "").walk():
        if block.tag != "div" or not block.has_class("col-md-6"):
            continue
        courses = []
        for row in block.walk():
            if row.tag != "tr":
                continue
            cells = [c.text() for c in row.children if isinstance(c, _Node) and c.tag == "td"]
            if len(cells) >= 5:
                courses.append({
                    "code": cells[0], "name": cells[1], "credits": cells[3],
                    "grade": cells[4], "points": cells[5] if len(cells) > 5 else "",
                })
        if not courses:
            continue
        title = next((n.text() for n in block.walk() if n.tag in ("h1", "h2", "h3", "h4", "h5", "h6")), "")
        summary = [n.text() for n in block.walk() if n.tag == "span" and ":" in n.text()]
        semesters.append({
            "semester": title or f"Semester {len(semesters) + 1}",
            "summary": summary,
            "courses": courses,
        })
    return semesters or None


def merge(old: dict, marks: list | None, transcript: list | None, *, now: datetime) -> tuple[dict, list[str]]:
    """The new snapshot, and one line per change. Lines never contain a value.

    The first time a part is read it produces no lines: everything would be "new".
    """
    data = dict(old)
    updates: list[str] = []
    stamp = now.isoformat()

    if marks is not None:
        before = {
            (c["course"], i["type"], i["name"]): i
            for c in old.get("marks") or [] for i in c["items"]
        }
        for course in marks:
            for item in course["items"]:
                previous = before.get((course["course"], item["type"], item["name"]))
                value = item["obtained"].strip()
                if previous and previous["obtained"] == item["obtained"]:
                    item["changed"] = previous.get("changed", "")
                elif "marks" in old and value not in _NO_VALUE:
                    item["changed"] = stamp
                    updates.append(f"{course['course']}: {item['type']} marks updated")
        data["marks"] = marks

    if transcript is not None:
        grades = {
            (s["semester"], c["code"]): c["grade"]
            for s in old.get("transcript") or [] for c in s["courses"]
        }
        for semester in transcript:
            for course in semester["courses"]:
                grade = course["grade"].strip()
                if "transcript" in old and grade not in _NO_VALUE \
                        and grades.get((semester["semester"], course["code"])) != course["grade"]:
                    updates.append(f"{course['name']}: grade updated")
        data["transcript"] = transcript

    return data, list(dict.fromkeys(updates))


# --- Storage ---------------------------------------------------------------


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def account(conn, *, user_id: int) -> dict:
    """What the Flex page shows: the snapshot, when it was read, whether a phone is linked."""
    row = conn.execute(
        "SELECT token_hash, data, synced_at FROM flex_accounts WHERE user_id = ?", (user_id,)
    ).fetchone()
    if row is None:
        return {"linked": False, "data": {}, "synced_at": None}
    return {
        "linked": row["token_hash"] is not None,
        "data": json.loads(row["data"]) if row["data"] else {},
        "synced_at": row["synced_at"],
    }


def new_code(conn, *, user_id: int, now: datetime | None = None) -> str:
    """A one-time code. The Connect Flex button hands it to the phone app."""
    now = now or datetime.now(timezone.utc)
    code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
    expires = (now + timedelta(minutes=_CODE_MINUTES)).isoformat()
    conn.execute(
        "INSERT INTO flex_accounts (user_id, code_hash, code_expires_at) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET code_hash = excluded.code_hash, "
        "code_expires_at = excluded.code_expires_at",
        (user_id, _hash(code), expires),
    )
    conn.commit()
    return code


def code_owner(conn, *, code: str, now: datetime | None = None) -> str | None:
    """Which account a valid code links to, so the app can ask before linking.
    ragra:token-scoped - the code is the key. The code is not used up."""
    now = now or datetime.now(timezone.utc)
    row = conn.execute(
        "SELECT u.email, u.display_name FROM flex_accounts f JOIN users u ON u.id = f.user_id "
        "WHERE f.code_hash = ? AND f.code_expires_at > ?",
        (_hash(code.strip().upper()), now.isoformat()),
    ).fetchone()
    return (row["email"] or row["display_name"] or "Ragra account") if row else None


def link(conn, *, code: str, now: datetime | None = None) -> str | None:
    """Swap a valid code for the phone's token. ragra:token-scoped - the code is the key."""
    now = now or datetime.now(timezone.utc)
    token = secrets.token_urlsafe(32)
    done = conn.execute(
        "UPDATE flex_accounts SET token_hash = ?, code_hash = NULL, code_expires_at = NULL "
        "WHERE code_hash = ? AND code_expires_at > ?",
        (_hash(token), _hash(code.strip().upper()), now.isoformat()),
    ).rowcount
    conn.commit()
    return token if done == 1 else None


def user_for_token(conn, *, token: str) -> int | None:
    """Whose phone this is. ragra:token-scoped - the token is the lookup key."""
    row = conn.execute("SELECT user_id FROM flex_accounts WHERE token_hash = ?", (_hash(token),)).fetchone()
    return row["user_id"] if row else None


def save(conn, *, user_id: int, data: dict, now: datetime) -> None:
    conn.execute(
        "UPDATE flex_accounts SET data = ?, synced_at = ? WHERE user_id = ?",
        (json.dumps(data), now.isoformat(), user_id),
    )
    conn.commit()


def forget(conn, *, user_id: int) -> None:
    """Delete the marks and unlink the phone."""
    conn.execute("DELETE FROM flex_accounts WHERE user_id = ?", (user_id,))
    conn.commit()
