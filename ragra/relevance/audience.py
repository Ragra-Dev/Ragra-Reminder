"""Optional per-student audience filter for shared Classroom posts."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, replace
from datetime import date, datetime

from ragra.db import repo
from ragra.relevance.audience_text import (
    YEAR, AudienceGroup, mentions, normalize_department, normalize_year, parse_section_code,
)
from ragra.relevance.engine import RelevanceDecision, is_relevant
from ragra.relevance.profile import UserAcademicProfile, load_profile
from ragra.timetable.enrollment import REPEAT
from ragra.timetable.normalize import normalize_course_text, normalize_section
from ragra.tz import campus_zone

_FAST_EMAIL = re.compile(
    r"(?:[a-z](?P<prefix_year>\d{2})|\b(?P<suffix_year>\d{2})[a-z])-?\d{4}"
    r"@(?:[a-z][a-z0-9-]*\.)?nu\.edu\.pk",
    re.I,
)


@dataclass(frozen=True)
class ClassroomFilter(AudienceGroup):
    @classmethod
    def from_inputs(
        cls, section: str, batch: str, department: str = "", semester: str = ""
    ) -> ClassroomFilter:
        section, batch = section.strip().upper(), batch.strip().lstrip("'")
        department, semester = department.strip(), semester.strip()
        if section and not re.fullmatch(r"[A-Z]", section):
            raise ValueError("Enter one section letter, such as G.")
        if batch and not re.fullmatch(YEAR, batch):
            raise ValueError("Enter a batch year, such as 25 or 2025.")
        if department and not normalize_department(department):
            raise ValueError("Choose a department from the list.")
        if semester and not re.fullmatch(r"[1-9]|1[0-2]", semester):
            raise ValueError("Enter a semester number from 1 to 12.")
        return cls(section, normalize_year(batch), normalize_department(department), int(semester) if semester else None)

    @property
    def enabled(self) -> bool:
        return bool(self.section or self.batch or self.department or self.semester)


def suggest_from_email(email: str, *, today: date | None = None) -> ClassroomFilter:
    """Suggest a FAST batch and semester without changing a saved setting."""
    match = _FAST_EMAIL.fullmatch(email.strip())
    if not match:
        return ClassroomFilter()
    today = today or datetime.now(campus_zone()).date()
    batch = normalize_year(match["prefix_year"] or match["suffix_year"])
    semester = 2 * (today.year - int(batch)) + int(today.month >= 7)
    if semester < 1:
        return ClassroomFilter()
    return ClassroomFilter(batch=batch, semester=semester if semester <= 12 else None)


def load_filter(conn: sqlite3.Connection, *, user_id: int) -> ClassroomFilter:
    user = repo.get_user(conn, user_id=user_id)
    if user is None:
        return ClassroomFilter()
    return ClassroomFilter(
        user["classroom_filter_section"] or "",
        user["classroom_filter_batch"] or "",
        user["classroom_filter_department"] or "",
        user["classroom_filter_semester"],
    )


def _course_filter(
    configured: ClassroomFilter, course_name: str, profile: UserAcademicProfile
) -> ClassroomFilter:
    name = normalize_course_text(course_name)
    candidates = []
    for course in profile.enrollment_config.get("enrollment", ()):
        names = [normalize_course_text(label) for label in (course.course_name, *course.aliases)]
        matches = [len(label) for label in names if label and f" {label} " in f" {name} "]
        if matches:
            candidates.append((max(matches), course))
    if not candidates:
        return configured
    longest = max(length for length, _ in candidates)
    courses = [course for length, course in candidates if length == longest]
    if len(courses) != 1:
        return configured
    course = courses[0]
    normalized = normalize_section(course.section)
    group = parse_section_code(normalized) or parse_section_code(normalized.rsplit("-", 1)[-1]) or AudienceGroup()
    repeat = course.enrollment_type == REPEAT
    batch = normalize_year(course.batch_year) if course.batch_year and re.fullmatch(YEAR, course.batch_year) else ""
    return ClassroomFilter(
        (group.section or configured.section) if configured.section else "",
        (batch or group.batch or ("" if repeat else configured.batch)) if configured.batch else "",
        (group.department or configured.department) if configured.department else "",
        (group.semester or (None if repeat else configured.semester)) if configured.semester else None,
    )


def _specific_groups(groups: frozenset[AudienceGroup]) -> set[AudienceGroup]:
    """Drop a repeated generic label when a fuller code names the same section."""
    return {
        group
        for group in groups
        if not any(
            other != group
            and other.section == group.section
            and (not group.batch or group.batch == other.batch)
            and (not group.department or group.department == other.department)
            and (not group.semester or group.semester == other.semester)
            for other in groups
        )
    }


def _groups_conflict(first: set[AudienceGroup], second: set[AudienceGroup]) -> bool:
    def same_audiences(left: set[AudienceGroup], right: set[AudienceGroup]) -> bool:
        return all(any(group.matches(other) for other in right) for group in left)

    return bool(first and second and not (same_audiences(first, second) or same_audiences(second, first)))


def classify(
    title: str, description: str, course_name: str, profile: UserAcademicProfile, configured: ClassroomFilter
) -> RelevanceDecision:
    if not configured.enabled:
        return is_relevant(title, description, course_name, profile)
    target = _course_filter(configured, course_name, profile)
    heading, body = mentions(title, title=True), mentions(description, opening=not title.strip())
    if heading.ambiguous or body.ambiguous:
        return RelevanceDecision.UNKNOWN
    all_sections = heading.all_sections or body.all_sections
    all_batches = heading.all_batches or body.all_batches
    all_semesters = heading.all_semesters or body.all_semesters

    def broad_scope(group: AudienceGroup) -> AudienceGroup:
        return replace(
            group,
            section="" if all_sections else group.section,
            batch="" if all_batches else group.batch,
            semester=None if all_semesters else group.semester,
        )

    first = {broad_scope(group) for group in _specific_groups(heading.groups)}
    second = {broad_scope(group) for group in _specific_groups(body.groups)}
    if _groups_conflict(first, second):
        return RelevanceDecision.UNKNOWN

    constraints = {}
    for field, left, right, all_audiences in (
        ("batch", heading.batches, body.batches, all_batches),
        ("department", heading.departments, body.departments, False),
        ("semester", heading.semesters, body.semesters, all_semesters),
    ):
        if all_audiences:
            continue
        if left and right and not (left <= right or right <= left):
            return RelevanceDecision.UNKNOWN
        if left or right:
            constraints[field] = left | right

    def matches_constraints(group: AudienceGroup) -> bool:
        return all(not (value := getattr(group, field)) or value in choices for field, choices in constraints.items())

    groups = _specific_groups(frozenset(first | second))
    consistent = [group for group in groups if matches_constraints(group)]
    if groups and not consistent:
        return RelevanceDecision.UNKNOWN
    target = broad_scope(target)
    if not matches_constraints(target) or (consistent and not any(group.matches(target) for group in consistent)):
        return RelevanceDecision.OTHER_AUDIENCE
    return RelevanceDecision.RELEVANT


def store_decision(
    conn: sqlite3.Connection, *, user_id: int, task_id: int, course_name: str, decision: RelevanceDecision
) -> None:
    reason = None if decision is RelevanceDecision.RELEVANT else f"{decision.value} for course {course_name!r}"
    repo.set_task_relevance(
        conn, user_id=user_id, task_id=task_id, relevance=decision.value, reason=reason, commit=False
    )


def save_filter(conn: sqlite3.Connection, *, user_id: int, configured: ClassroomFilter) -> None:
    """Save this student's filter and reclassify previously imported posts together."""
    with conn:
        conn.execute(
            """UPDATE users SET classroom_filter_section = ?, classroom_filter_batch = ?,
               classroom_filter_department = ?, classroom_filter_semester = ? WHERE id = ?""",
            (configured.section or None, configured.batch or None,
             configured.department or None, configured.semester, user_id),
        )
        reclassify_posts(conn, user_id=user_id, configured=configured)


def reclassify_posts(conn: sqlite3.Connection, *, user_id: int, configured: ClassroomFilter) -> None:
    """Re-evaluate saved posts inside the caller's filter-update transaction."""
    profile = load_profile(conn, user_id=user_id)
    rows = conn.execute(
        """SELECT tasks.id, tasks.title, tasks.description, tasks.source_type, courses.name AS course_name
           FROM tasks JOIN courses ON courses.id = tasks.course_id AND courses.user_id = tasks.user_id
           WHERE tasks.user_id = ? AND tasks.source_type IN ('coursework', 'announcement', 'material')""",
        (user_id,),
    ).fetchall()
    for row in rows:
        description = row["description"] or ""
        title = row["title"]
        if row["source_type"] == "announcement" and description:
            title = ""
        decision = classify(title, description, row["course_name"], profile, configured)
        store_decision(conn, user_id=user_id, task_id=row["id"], course_name=row["course_name"], decision=decision)
