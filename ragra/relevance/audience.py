"""Optional per-student audience filter for shared Classroom posts."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from ragra.db import repo
from ragra.relevance.audience_text import YEAR, mentions, normalize_year
from ragra.relevance.engine import RelevanceDecision, is_relevant
from ragra.relevance.profile import UserAcademicProfile, load_profile
from ragra.timetable.enrollment import REPEAT
from ragra.timetable.normalize import normalize_course_text, normalize_section


@dataclass(frozen=True)
class ClassroomFilter:
    section: str = ""
    batch: str = ""

    @classmethod
    def from_inputs(cls, section: str, batch: str) -> ClassroomFilter:
        section, batch = section.strip().upper(), batch.strip().lstrip("'")
        if section and not re.fullmatch(r"[A-Z]", section):
            raise ValueError("Enter one section letter, such as G.")
        if batch and not re.fullmatch(YEAR, batch):
            raise ValueError("Enter a batch year, such as 25 or 2025.")
        return cls(section, normalize_year(batch))

    @property
    def enabled(self) -> bool:
        return bool(self.section or self.batch)


def load_filter(conn: sqlite3.Connection, *, user_id: int) -> ClassroomFilter:
    user = repo.get_user(conn, user_id=user_id)
    if user is None:
        return ClassroomFilter()
    return ClassroomFilter(user["classroom_filter_section"] or "", user["classroom_filter_batch"] or "")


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
    section = normalize_section(course.section).rsplit("-", 1)[-1]
    batch = normalize_year(course.batch_year) if course.batch_year and re.fullmatch(YEAR, course.batch_year) else ""
    return ClassroomFilter(
        (section if re.fullmatch(r"[A-Z]", section) else configured.section) if configured.section else "",
        (batch or (configured.batch if course.enrollment_type != REPEAT else "")) if configured.batch else "",
    )


def classify(
    title: str, description: str, course_name: str, profile: UserAcademicProfile, configured: ClassroomFilter
) -> RelevanceDecision:
    if not configured.enabled:
        return is_relevant(title, description, course_name, profile)
    target = _course_filter(configured, course_name, profile)
    heading, body = mentions(title, title=True), mentions(description, opening=not title.strip())
    if heading.ambiguous or body.ambiguous:
        return RelevanceDecision.UNKNOWN
    mismatch = False
    for first, second, all_audiences, expected in (
        (heading.sections, body.sections, heading.all_sections or body.all_sections, target.section),
        (heading.batches, body.batches, heading.all_batches or body.all_batches, target.batch),
    ):
        if all_audiences:
            continue
        if first and second and not (first <= second or second <= first):
            return RelevanceDecision.UNKNOWN
        mentioned = first | second
        if expected and mentioned and expected not in mentioned:
            mismatch = True
    return RelevanceDecision.OTHER_AUDIENCE if mismatch else RelevanceDecision.RELEVANT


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
            "UPDATE users SET classroom_filter_section = ?, classroom_filter_batch = ? WHERE id = ?",
            (configured.section or None, configured.batch or None, user_id),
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
