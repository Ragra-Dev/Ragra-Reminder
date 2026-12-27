from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from ragra.db import repo
from ragra.db.connection import connect_closing
from ragra.relevance.audience import ClassroomFilter, classify, load_filter, suggest_from_email
from ragra.relevance.engine import RelevanceDecision
from ragra.relevance.profile import load_profile
from ragra.sync.classroom_sync import sync_classroom
from ragra.web.app import create_app
from tests.support import make_user, owner_id, sign_in


@pytest.mark.parametrize(
    "title,description,expected",
    [
        ("Lab due for Section G, Batch 25", "", "relevant"),
        ("Quiz for sections G and H", "", "relevant"),
        ("Department seminar", "", "relevant"),
        ("Exercise", "Read Section A of the handout", "relevant"),
        ("Assignment CS-101", "Use pages 24 and 25", "relevant"),
        ("Only Section H", "", "other_audience"),
        ("Deadline", "Submit if you are in Batch 2024.", "other_audience"),
        ("For all sections in Batch 24", "", "other_audience"),
        ("All batches in Section H", "", "other_audience"),
        ("Lab CS-25-G", "", "relevant"),
        ("Lab BSCS-24-G", "", "other_audience"),
        ("Section G", "This is actually for Section H", "unknown"),
        ("Sections A-H", "", "unknown"),
        ("For Batches 24–26", "", "unknown"),
    ],
)
def test_filter_uses_explicit_audiences_and_keeps_general_posts(title, description, expected):
    configured = ClassroomFilter.from_inputs("g", "25")
    result = classify(title, description, "Shared department Classroom", load_profile(), configured)
    assert result is RelevanceDecision(expected)


def test_a_repeat_course_can_use_its_own_section_and_unknown_batch():
    configured = ClassroomFilter.from_inputs("G", "25")
    result = classify("Section C, Batch 24", "", "OOP Theory", load_profile(), configured)
    assert result is RelevanceDecision.RELEVANT


class SharedClassroom:
    def list_courses(self):
        return [{"id": "department", "name": "Shared department Classroom"}]

    def list_submissions(self, course_id):
        return []

    def list_course_work(self, course_id):
        due = datetime.now(timezone.utc) + timedelta(days=3)
        return [
            {"id": identifier, "title": title, "dueDate": {"year": due.year, "month": due.month, "day": due.day}}
            for identifier, title in (
                ("g", "G deadline · Section G, Batch 25"),
                ("h", "H deadline · Section H"),
                ("general", "General deadline"),
            )
        ]

    def list_announcements(self, course_id):
        return [
            {"id": "other-batch", "text": "Other batch meeting · Batch 24"},
            {"id": "all", "text": "Department-wide seminar"},
        ]

    def list_course_materials(self, course_id):
        return []


def test_profile_filter_reclassifies_existing_and_future_posts_per_student(tmp_path):
    db = tmp_path / "audience.db"
    with connect_closing(db) as conn:
        student = owner_id(conn)
        other = make_user(conn, google_sub="other-section")
        for user in (student, other):
            assert sync_classroom(conn, SharedClassroom(), user_id=user).errors == []

    with TestClient(create_app(db)) as client:
        sign_in(client, db, user_id=student)
        assert "H deadline" in client.get("/deadlines").text
        post = client.post("/account/classroom-filter", data={"section": "g", "batch": "25"}, follow_redirects=False)
        assert post.status_code == 303
        deadlines = client.get("/deadlines").text
        assert "G deadline" in deadlines and "General deadline" in deadlines
        assert "H deadline" not in deadlines
        announcements = client.get("/announcements").text
        assert "Department-wide seminar" in announcements and "Other batch meeting" not in announcements

        with connect_closing(db) as conn:
            assert load_filter(conn, user_id=student) == ClassroomFilter(section="G", batch="2025")
            assert not load_filter(conn, user_id=other).enabled
            assert sync_classroom(conn, SharedClassroom(), user_id=student).errors == []
            future = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
            reminders = repo.due_pending_reminders(conn, user_id=student, now=future)
            assert any("G deadline" in row["task_title"] for row in reminders)
            assert all("H deadline" not in row["task_title"] for row in reminders)
            assert repo.get_task_by_source(
                conn, user_id=student, course_id=conn.execute(
                    "SELECT id FROM courses WHERE user_id = ? AND external_id = ?", (student, "department")
                ).fetchone()[0], source_type="coursework", external_id="h"
            )["relevance"] == "other_audience"

        sign_in(client, db, user_id=other)
        assert "H deadline" in client.get("/deadlines").text
        sign_in(client, db, user_id=student)
        assert client.post("/account/classroom-filter", data={"section": "GG"}, follow_redirects=False).status_code == 400
        client.post("/account/classroom-filter", data={"section": "", "batch": ""})
        assert "H deadline" in client.get("/deadlines").text
        assert "Other batch meeting" in client.get("/announcements").text



@pytest.mark.parametrize(
    "title,description,section,expected",
    [
        ("", "Demo slots for section A B C D E F G H are listed below.", "G", "relevant"),
        ("", "Demo slots for section A B C D E F G H are listed below.", "J", "other_audience"),
        ("", "A B C\nMake-up class tomorrow.", "G", "other_audience"),
        ("", "A B C please attend the make-up lab.", "H", "other_audience"),
        ("", "For all sections in the 23rd Batch.", "G", "other_audience"),
        ("", "Project dates\nSections:\nA B C D", "C", "relevant"),
        ("", "Project dates\nSections:\nA B C D", "H", "other_audience"),
        ("", "Project dates\nA B C: Make-up class tomorrow.", "C", "relevant"),
        ("", "Project dates\nA B C: Make-up class tomorrow.", "H", "other_audience"),
        ("", "A B C\n0 0 1\n0 1 0", "H", "relevant"),
        ("", "Calculate the product of matrices A B C.", "H", "relevant"),
        ("Lab Task 10 (Sec G)", "", "G", "relevant"),
        ("Lab Task 10 (Sec G)", "", "H", "other_audience"),
        ("", "AOA Students F,G,H,J!\nThe demos have concluded.", "G", "relevant"),
        ("", "Link for H and J demos is uploaded.", "G", "other_audience"),
        ("", "Dear B, D and J section, you have a quiz.", "J", "relevant"),
        ("", "Dear B, D and J section, you have a quiz.", "H", "other_audience"),
        ("", "Project demos for H and J", "G", "other_audience"),
        ("", "Dear Students (CS-B), fill your slots.\nAttachment: Demo Sheet CS-A,B and E", "A", "other_audience"),
        ("", "Dear Students (CS-B), fill your slots.", "B", "relevant"),
        ("", "Dear Students of Section CS-3A", "A", "relevant"),
        ("", "BSCS 3H\nAll students please come to class", "H", "relevant"),
        ("", "BSCS 3H\nAll students please come to class", "G", "other_audience"),
        ("Quiz 7 - CSA", "", "G", "other_audience"),
        ("Quiz7 Solution-F,G,H,J", "", "G", "relevant"),
        ("Quiz7 Solution-F,G,H,J", "", "A", "other_audience"),
        ("DSA course overview", "", "G", "relevant"),
        ("Makeup Lab (Section G)", "All students are requested to attend.", "H", "other_audience"),
        ("Section G", "This message is for everyone in today's lab.", "H", "other_audience"),
        ("Section F,G,H,J", "Section H: Please share the photo.", "G", "relevant"),
        ("", "TA1 - Section F,G\nTA2 - Section H,J", "H", "relevant"),
        ("", "TA1 - Section F,G\nTA2 - Section H,J", "E", "other_audience"),
        ("", "Section G: collect your exam.\nSection F,G,H,J: queries will be resolved.", "H", "relevant"),
        ("", "Please enter your roll number and section.\nThe room is C-305.", "H", "relevant"),
        ("", "Quiz from section 6.4, 6.5 and 6.6.", "H", "relevant"),
        ("", "You gained access to the lab, for all sections.", "H", "relevant"),
        ("", "The syllabus is attached. Use filename example CS3-A.", "G", "relevant"),
        ("", "Only the 25th Batch should submit.", "G", "relevant"),
        ("", "Only the 23rd Batch should submit.", "G", "other_audience"),
    ],
)
def test_shared_classroom_examples(title, description, section, expected):
    configured = ClassroomFilter.from_inputs(section, "25")
    result = classify(title, description, "Shared department Classroom", load_profile(), configured)
    assert result is RelevanceDecision(expected)


@pytest.mark.parametrize(
    "title,description,visible",
    [
        ("Section F", "", True),
        ("Section H", "", False),
        ("Quiz for CS-3F", "", True),
        ("Quiz for CS-5F", "", False),
        ("Quiz for AI-3F", "", False),
        ("For CS-F", "", True),
        ("For AI-F", "", False),
        ("For BCS-3F", "", True),
        ("", "Dear students of (CS-3F) and (DS-3H)", True),
        ("", "Dear students of (DS-3F) and (CS-3H)", False),
        ("For AI & DS students", "", False),
        ("", "Announcement only for: BSDS-3A", False),
        ("For AI and SE: lab instructions", "", False),
        ("For FSC (CS & DS all sections)", "", True),
        ("", "For FSC (AI & DS all sections)", False),
        ("For all sections in Batch 2024", "", False),
        ("Batch 25", "", True),
        ("For Semester 3", "", True),
        ("For Semesters 1, 3 and 5", "", True),
        ("For Semester 5", "", False),
        ("Section 3F, 3H", "", True),
        ("Section 5F", "", False),
        ("Assignment CS-101", "Section 6.4 of the textbook", True),
        ("AI workshop tomorrow", "", True),
        ("For CS-3F", "This is actually for AI-3F", True),
        ("CS-25-F", "For Batch 24", True),
        ("", "Section A B C D E F G H", True),
        ("", "Department of AI: lab attendance", False),
        ("", "Department seminar for all students", True),
    ],
)
def test_filter_matches_only_explicit_department_batch_and_semester(title, description, visible):
    configured = ClassroomFilter.from_inputs("F", "25", "CS", "3")
    decision = classify(title, description, "Shared Classroom", load_profile(), configured)
    assert (decision is not RelevanceDecision.OTHER_AUDIENCE) is visible


@pytest.mark.parametrize("email", ["25i-0701@isb.nu.edu.pk", "i250701@isb.nu.edu.pk"])
def test_email_suggests_batch_and_semester_with_fall_intake(email):
    assert suggest_from_email(email, today=date(2026, 12, 24)) == ClassroomFilter(batch="2025", semester=3)
    assert suggest_from_email(email, today=date(2027, 2, 1)) == ClassroomFilter(batch="2025", semester=4)


def test_semester_suggestion_uses_only_fast_roll_numbers():
    today = date(2026, 12, 24)
    assert suggest_from_email("i260001@isb.nu.edu.pk", today=today).semester == 1
    assert suggest_from_email("i240001@isb.nu.edu.pk", today=today).semester == 5
    assert not suggest_from_email("i250701@example.com", today=today).enabled
    assert not suggest_from_email("i270701@isb.nu.edu.pk", today=today).enabled


def test_profile_persists_chosen_department_and_semester_without_auto_applying_email_guess(tmp_path):
    db = tmp_path / "cohort.db"
    with connect_closing(db) as conn:
        uid = make_user(conn, google_sub="sample-fast-student", display_name="Sample student")
        conn.execute("UPDATE users SET email = ? WHERE id = ?", ("i250701@isb.nu.edu.pk", uid))
        conn.commit()

    with TestClient(create_app(db)) as client:
        sign_in(client, db, user_id=uid)
        assert "Use suggested batch 2025" in client.get("/account").text
        with connect_closing(db) as conn:
            assert not load_filter(conn, user_id=uid).enabled

        data = {"section": "F", "batch": "25", "department": "BSCS", "semester": "3"}
        assert client.post("/account/classroom-filter", data=data, follow_redirects=False).status_code == 303
        with connect_closing(db) as conn:
            assert load_filter(conn, user_id=uid) == ClassroomFilter("F", "2025", "CS", 3)

        assert client.post("/account/classroom-filter", data={**data, "semester": "19"}).status_code == 400


def test_repeat_enrollment_can_match_its_named_section_in_another_semester():
    configured = ClassroomFilter.from_inputs("G", "25", "CS", "3")
    result = classify("Quiz for CS-1C", "", "OOP Theory", load_profile(), configured)
    assert result is RelevanceDecision.RELEVANT
