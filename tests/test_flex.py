"""Student Flex: reading the two pages, what gets announced, and the phone link."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from ragra import flex
from ragra.web import csrf
from ragra.web.app import create_app


def marks_page(quiz1="8", quiz2=""):
    def row(number, obtained):
        return (f'<tr class="calculationrow"><td>{number}</td><td class="weightage">5</td>'
                f'<td class="ObtMarks">{obtained}</td><td class="GrandTotal">10</td>'
                '<td class="AverageMarks">6</td><td class="MinMarks">1</td><td class="MaxMarks">10</td></tr>')

    return f"""<ul><li><a href="#CS2001">Data Structures</a></li></ul>
    <div class="tab-content"><div class="tab-pane active" id="CS2001"><br>
      <div id="CS2001-Quiz"><table><tbody>{row(1, quiz1)}{row(2, quiz2)}</tbody></table></div>
      <div id="CS2001-Sessional_I"><table><tbody>{row(1, "24")}</tbody></table></div>
      <div id="CS2001-Grand_Total_Marks"><table><tbody></tbody></table></div>
    </div></div>"""


def transcript_page(grade=""):
    return f"""<div class="row"><div class="col-md-6"><h5>Fall 2026</h5>
      <span>CGPA: 3.10</span><table><tbody><tr><td>CS2001</td><td>Data Structures</td>
      <td>G</td><td>3</td><td>{grade}</td><td></td></tr></tbody></table></div></div>"""


NOW = datetime(2026, 12, 27, tzinfo=timezone.utc)


def test_marks_are_read_by_course_and_type():
    [course] = flex.parse_marks(marks_page())
    assert course["course"] == "Data Structures"
    assert [(i["type"], i["name"], i["obtained"]) for i in course["items"]] == [
        ("Quiz", "1", "8"), ("Quiz", "2", ""), ("Sessional I", "1", "24"),
    ]


def test_unknown_page_is_not_read_as_empty():
    assert flex.parse_marks('<form id="frmlogin"></form>') is None
    assert flex.parse_transcript("<h2>Runtime Error</h2>") is None


def test_first_read_is_silent_then_changes_are_named_without_values():
    data, updates = flex.merge({}, flex.parse_marks(marks_page()),
                               flex.parse_transcript(transcript_page()), now=NOW)
    assert updates == []
    data, updates = flex.merge(data, flex.parse_marks(marks_page(quiz2="9.5")),
                               flex.parse_transcript(transcript_page("A-")), now=NOW)
    assert updates == ["Data Structures: Quiz marks updated", "Data Structures: grade updated"]
    assert flex.merge(data, flex.parse_marks(marks_page(quiz2="9.5")), None, now=NOW)[1] == []
    assert flex.merge(data, None, None, now=NOW)[0] == data


def test_code_links_one_phone_once_and_expires(conn):
    code = flex.new_code(conn, user_id=1)
    assert flex.link(conn, code="WRONG123") is None
    assert flex.code_owner(conn, code="WRONG123") is None
    assert flex.code_owner(conn, code=code) == flex.code_owner(conn, code=code) != None  # asking does not spend it
    token = flex.link(conn, code=code.lower())
    assert flex.code_owner(conn, code=code) is None
    assert flex.user_for_token(conn, token=token) == 1
    assert flex.link(conn, code=code) is None
    old = flex.new_code(conn, user_id=1, now=datetime.now(timezone.utc) - timedelta(hours=1))
    assert flex.code_owner(conn, code=old) is None
    assert flex.link(conn, code=old) is None


def test_link_sync_show_and_delete(tmp_path):
    client = TestClient(create_app(tmp_path / "flex.db"), client=("127.0.0.1", 5000),
                        base_url="http://127.0.0.1")
    first_page = client.get("/flex").text
    assert "data-connect" in first_page and "X-CSRF-Token" in first_page
    assert "Connecting Flex needs an Android phone for now." in first_page
    token_of = lambda: csrf.token_for(csrf.session_token_from(type("R", (), {"cookies": client.cookies})()))
    assert client.post("/flex/connect").status_code == 403
    code = client.post("/flex/connect", headers={"X-CSRF-Token": token_of()}).json()["code"]

    phone = TestClient(client.app)
    assert phone.post("/flex/app/account", json={"code": code}).json()["account"]
    assert phone.post("/flex/app/account", json={"code": "NOPE"}).status_code == 401
    token = phone.post("/flex/app/link", json={"code": code}).json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    first = phone.post("/flex/app/sync", headers=auth,
                       json={"marks": marks_page(), "transcript": transcript_page()})
    assert first.json()["updates"] == []
    second = phone.post("/flex/app/sync", headers=auth, json={"marks": marks_page(quiz2="7")})
    assert second.json()["updates"] == ["Data Structures: Quiz marks updated"]
    assert phone.post("/flex/app/sync", headers=auth, json={"marks": "<p>x</p>"}).status_code == 422

    shown = client.get("/flex").text
    assert "Data Structures" in shown and "Sessional I" in shown and "Fall 2026" in shown

    assert client.post("/flex/delete", data={"csrf_token": token_of()},
                       follow_redirects=False).status_code == 303
    assert phone.post("/flex/app/sync", headers=auth, json={}).status_code == 401
    assert "Data Structures" not in client.get("/flex").text
