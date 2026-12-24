"""Optional per-student audience filter for shared Classroom posts."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from ragra.db import repo
from ragra.relevance.engine import RelevanceDecision, is_relevant
from ragra.relevance.profile import UserAcademicProfile, load_profile
from ragra.relevance.sections import extract_sections
from ragra.timetable.enrollment import REPEAT
from ragra.timetable.normalize import normalize_course_text, normalize_section

_YEAR = r"(?:20\d{2}|\d{2})"
_BATCH_LIST = re.compile(
    rf"\bbatch(?:es)?[ \t:#-]+(['’]?{_YEAR}(?:\s*(?:,|&|/|\band\b)\s*['’]?{_YEAR})*)\b", re.I
)
_BATCH_SUFFIX = re.compile(rf"\b({_YEAR})\s+batch\b", re.I)
_BATCH_RANGE = re.compile(rf"\bbatch(?:es)?[ \t:#-]+['’]?{_YEAR}\s*(?:[-–]|\bto\b)\s*['’]?{_YEAR}\b", re.I)
_ALL_BATCHES = re.compile(r"\ball\s+batches\b", re.I)
_ALL_SECTIONS = re.compile(r"\ball\s+sections?\b", re.I)
_ALL_STUDENTS = re.compile(r"\bfor\s+(?:everyone|all\s+students)\b", re.I)
_COMPACT = re.compile(
    rf"\b(?:BS)?(?:CS|SE|AI|DS|CY|EE|BBA|BA|AF)-?({_YEAR})-([A-Z])\b", re.I
)
_NEGATIVE_TARGET = re.compile(r"\b(?:except|excluding|not\s+for)\s+(?:sections?|sec\.?|batches?)\b", re.I)
_READING_SECTION = re.compile(
    r"\b(?:see|read|refer\s+to)\s+sec(?:tion)?s?\.?\s+[a-z]\b|\bsection\s+[a-z]\s+of\s+(?:the|this)\b",
    re.I,
)


def _year(value: str) -> str:
    return "20" + value if len(value) == 2 else value


@dataclass(frozen=True)
class ClassroomFilter:
    section: str = ""
    batch: str = ""

    @classmethod
    def from_inputs(cls, section: str, batch: str) -> ClassroomFilter:
        section, batch = section.strip().upper(), batch.strip().lstrip("'")
        if section and not re.fullmatch(r"[A-Z]", section):
            raise ValueError("Enter one section letter, such as G.")
        if batch and not re.fullmatch(_YEAR, batch):
            raise ValueError("Enter a batch year, such as 25 or 2025.")
        return cls(section, _year(batch))

    @property
    def enabled(self) -> bool:
        return bool(self.section or self.batch)


def load_filter(conn: sqlite3.Connection, *, user_id: int) -> ClassroomFilter:
    user = repo.get_user(conn, user_id=user_id)
    if user is None:
        return ClassroomFilter()
    return ClassroomFilter(user["classroom_filter_section"] or "", user["classroom_filter_batch"] or "")


@dataclass(frozen=True)
class _Mentions:
    sections: frozenset[str]
    batches: frozenset[str]
    all_sections: bool
    all_batches: bool
    ambiguous: bool


def _mentions(text: str) -> _Mentions:
    all_students = bool(_ALL_STUDENTS.search(text))
    sections = extract_sections(_READING_SECTION.sub("", _ALL_BATCHES.sub("", text)))
    batches = [_year(year) for match in _BATCH_LIST.finditer(text) for year in re.findall(_YEAR, match[1])]
    batches.extend(_year(year) for year in _BATCH_SUFFIX.findall(text))
    compact = _COMPACT.findall(text)
    return _Mentions(
        sections=frozenset(sections.sections) | frozenset(section.upper() for _, section in compact),
        batches=frozenset(batches) | frozenset(_year(year) for year, _ in compact),
        all_sections=all_students or bool(_ALL_SECTIONS.search(text)),
        all_batches=all_students or bool(_ALL_BATCHES.search(text)),
        ambiguous=sections.is_range or bool(_BATCH_RANGE.search(text) or _NEGATIVE_TARGET.search(text)),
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
    section = normalize_section(course.section).rsplit("-", 1)[-1]
    batch = _year(course.batch_year) if course.batch_year and re.fullmatch(_YEAR, course.batch_year) else ""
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
    heading, body = _mentions(title), _mentions(description)
    if heading.ambiguous or body.ambiguous:
        return RelevanceDecision.UNKNOWN
    mismatch = False
    for first, second, all_audiences, expected in (
        (heading.sections, body.sections, heading.all_sections or body.all_sections, target.section),
        (heading.batches, body.batches, heading.all_batches or body.all_batches, target.batch),
    ):
        if all_audiences:
            continue
        if first and second and first != second:
            return RelevanceDecision.UNKNOWN
        mentioned = first or second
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
