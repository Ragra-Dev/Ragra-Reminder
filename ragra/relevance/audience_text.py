"""Recognize audience wording used in Classroom post titles and bodies."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

YEAR = r"(?:20\d{2}|\d{2})"

DEPARTMENTS = ("CS", "AI", "SE", "DS", "CY", "EE", "BBA", "BA", "AF")
_DEPARTMENT = rf"(?:BS?)?(?:{'|'.join(DEPARTMENTS)})"
_SEMESTER = r"[1-9]"
_CODE = rf"{_DEPARTMENT}[ \t-]*(?:{YEAR}[ \t-]+|{_SEMESTER}[ \t-]*)?[A-Z](?![\w-])"
_CLEAR_CODE = rf"{_DEPARTMENT}(?:[ \t-]+|(?=\d))(?:{YEAR}[ \t-]+|{_SEMESTER}[ \t-]*)?[A-Z](?![\w-])"
_SEMESTER_SECTION = rf"{_SEMESTER}[ \t-]*[A-Z](?![\w-])"
_CODE_MATCH = re.compile(rf"(?<![\w-]){_CLEAR_CODE}", re.I)
_CODE_PARTS = re.compile(
    rf"(?P<department>{_DEPARTMENT})[ \t-]*(?:(?P<batch>{YEAR})[ \t-]+|(?P<semester>{_SEMESTER})[ \t-]*)?(?P<section>[A-Z])",
    re.I,
)
_SEMESTER_SECTION_PARTS = re.compile(rf"(?P<semester>{_SEMESTER})[ \t-]*(?P<section>[A-Z])", re.I)
_LABEL = rf"(?:{_CODE}|[A-Z](?![\w-]))"
_UPPER_LABEL = rf"(?:{_CODE}|(?-i:[A-Z])(?![\w-]))"
# Lowercase single letters are allowed after an explicit separator. A bare
# space joins uppercase letters or section codes, rather than ordinary words.
_JOINED_LABEL = rf"(?:[ \t]*(?:,|&|/|\band\b)[ \t]*{_LABEL}|[ \t]+{_UPPER_LABEL})"
_LABELS = rf"{_LABEL}{_JOINED_LABEL}*"
_MULTI = rf"{_UPPER_LABEL}{_JOINED_LABEL}+"
_SECTION_WORD = r"sec(?:tion)?s?\.?"
_SECTION_PREFIX = re.compile(rf"\b{_SECTION_WORD}[ \t:\-]+(?P<labels>{_LABELS})", re.I)
_NUMBERED_SECTION = re.compile(
    rf"\b{_SECTION_WORD}[ \t:\-]+(?P<labels>{_SEMESTER_SECTION}"
    rf"(?:{_JOINED_LABEL}|[ \t]*(?:,|&|/|\band\b|[ \t]+)[ \t]*{_SEMESTER_SECTION})*)",
    re.I,
)
_SECTION_SUFFIX = re.compile(
    rf"(?<![\w-])(?P<labels>{_MULTI}|{_UPPER_LABEL})(?:[ \t]+|-(?=sec))"
    rf"{_SECTION_WORD}\b(?![ \t]+of\b)",
    re.I,
)
_SECTION_RANGE = re.compile(
    rf"\b{_SECTION_WORD}[ \t:\-]+[A-Z][ \t]*(?:[-–]|\bto\b)[ \t]*[A-Z]\b", re.I
)
_STUDENTS = re.compile(
    rf"\bstudents(?:[ \t]+(?:of|in|from))?(?:[ \t]*\([ \t]*|[ \t]+)(?P<labels>{_UPPER_LABEL}{_JOINED_LABEL}*)",
    re.I,
)
_CODE_GROUP = rf"\(?[ \t]*{_CLEAR_CODE}[ \t]*\)?"
_CODE_LIST = rf"{_CODE_GROUP}(?:[ \t]*(?:,|&|/|\band\b)[ \t]*{_CODE_GROUP})*"
_CODE_AUDIENCE = re.compile(
    rf"\b(?:for(?:[ \t]+students)?|students(?:[ \t]+(?:of|in|from))?|dear)"
    rf"(?:[ \t]*:[ \t]*|[ \t]+)(?P<labels>{_CODE_LIST})|(?P<before_students>{_CLEAR_CODE})[ \t]+students\b",
    re.I,
)
_SCHEDULE_TARGET = re.compile(
    rf"\bfor[ \t]+(?P<labels>{_UPPER_LABEL}{_JOINED_LABEL}*)[ \t]+(?:demos?|labs?|quizzes|quiz|students)\b",
    re.I,
)
_SCHEDULE_HEADING = re.compile(
    rf"\b(?:demos?|labs?|quizzes|quiz)(?:[ \t]+slots?)?[ \t]+for[ \t]+(?P<labels>{_MULTI})[ \t]*[!:.]?[ \t]*$",
    re.I,
)
_BARE_HEADING = re.compile(rf"^[ \t#*]*(?P<labels>{_MULTI})(?:[ \t]*(?P<colon>:)|[ \t]*[!.]?[ \t]*$)", re.I)
_ADDRESSED_LIST = re.compile(
    rf"^[ \t#*]*(?P<labels>{_MULTI})[ \t]+(?:students|please|will[ \t]+have|must|should)\b",
    re.I,
)
_AUDIENCE_INTRO = re.compile(r"\b(?:sections?|students|groups)[ \t]*:[ \t]*$", re.I)
_TABLE_ROW = re.compile(r"^[ \t]*[01](?:[ \t,|]+[01]){2,}\b")
_TITLE_SUFFIX = re.compile(rf"[-–][ \t]*(?P<labels>{_MULTI})[ \t]*\)?[ \t]*$", re.I)
_TITLE_CODE_SUFFIX = re.compile(rf"(?:[-–]|\()[ \t]*(?P<labels>{_CODE})[ \t]*\)?[ \t]*$", re.I)
_OPENING_CODE = re.compile(rf"^[ \t#*(]*(?P<labels>{_CLEAR_CODE})", re.I)
_WORD = re.compile(rf"(?<![\w-])(?:{_LABEL}|{_SEMESTER_SECTION})", re.I)
_BATCH_LIST = re.compile(
    rf"\bbatch(?:es)?[ \t:#-]+(['’]?{YEAR}(?:\s*(?:,|&|/|\band\b)\s*['’]?{YEAR})*)\b", re.I
)
_BATCH_SUFFIX = re.compile(rf"\b({YEAR})(?:st|nd|rd|th)?\s+batch\b", re.I)
_BATCH_RANGE = re.compile(rf"\bbatch(?:es)?[ \t:#-]+['’]?{YEAR}\s*(?:[-–]|\bto\b)\s*['’]?{YEAR}\b", re.I)
_ALL_BATCHES = re.compile(r"\ball\s+batches\b", re.I)
_ALL_SECTIONS = re.compile(r"\ball\s+sections?\b", re.I)
_ALL_SEMESTERS = re.compile(r"\ball\s+semesters?\b", re.I)
_TERM_NUMBER = r"(?:1[0-2]|[1-9])"
_SEMESTER_LIST = re.compile(
    rf"\bsem(?:ester)?s?\.?[ \t:#-]+({_TERM_NUMBER}(?:[ \t]*(?:,|&|/|\band\b)[ \t]*{_TERM_NUMBER})*)\b", re.I
)
_SEMESTER_SUFFIX = re.compile(rf"\b({_TERM_NUMBER})(?:st|nd|rd|th)[ \t]+semester\b", re.I)
_SEMESTER_RANGE = re.compile(
    rf"\bsem(?:ester)?s?\.?[ \t:#-]+{_TERM_NUMBER}[ \t]*(?:[-–]|\bto\b)[ \t]*{_TERM_NUMBER}\b", re.I
)
_DEPARTMENT_LIST = rf"{_DEPARTMENT}\b(?:[ \t]*(?:,|&|/|\band\b)[ \t]*{_DEPARTMENT}\b)*"
_DEPARTMENT_AUDIENCE = re.compile(
    rf"\b(?:for|dear)[ \t]+(?:all[ \t]+)?(?P<for_programs>{_DEPARTMENT_LIST})[ \t]+(?:students|all[ \t]+sections?)\b"
    rf"|\b(?:students|all[ \t]+sections?)[ \t]+(?:of|from|in)[ \t]+(?P<student_programs>{_DEPARTMENT_LIST})"
    rf"|(?P<shared_programs>{_DEPARTMENT_LIST})[ \t]+all[ \t]+sections?\b"
    rf"|^[ \t#]*(?P<opening_programs>{_DEPARTMENT_LIST})[ \t]+students\b"
    rf"|^[ \t#]*(?:for[ \t]+)?(?:department[ \t]+(?:of[ \t]+)?(?P<of_programs>{_DEPARTMENT_LIST})"
    rf"|(?P<department_only>{_DEPARTMENT_LIST})[ \t]+department\b)"
    rf"|^[ \t#]*for[ \t]+(?P<department_heading>{_DEPARTMENT_LIST})(?:[ \t]*:|[ \t]*$)",
    re.I | re.M,
)
_NEGATIVE_TARGET = re.compile(r"\b(?:except|excluding|not\s+for)\s+(?:sections?|sec\.?|batches?)\b", re.I)
_READING_SECTION = re.compile(
    r"\b(?:see|read|refer\s+to)\s+sec(?:tion)?s?\.?\s+[a-z]\b|\bsection\s+[a-z]\s+of\s+(?:the|this)\b",
    re.I,
)
_LINK_OR_EMAIL = re.compile(r"https?://\S+|\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", re.I)
_FILE_INSTRUCTION = re.compile(r"^[ \t]*(?:attachments?|filenames?|file names?|naming format)\s*:", re.I)
_LIST_SEPARATORS = re.compile(r"[ \t]*(?:[,/&]|\band\b)[ \t]*", re.I)


def normalize_year(value: str) -> str:
    return "20" + value if len(value) == 2 else value


def normalize_department(value: str) -> str:
    value = value.strip().upper()
    if value in DEPARTMENTS:
        return value
    return next((code for code in DEPARTMENTS if value in ("B" + code, "BS" + code)), "")


@dataclass(frozen=True)
class AudienceGroup:
    section: str = ""
    batch: str = ""
    department: str = ""
    semester: int | None = None

    def matches(self, other: AudienceGroup) -> bool:
        return all(
            not first or not second or first == second
            for first, second in zip(
                (self.section, self.batch, self.department, self.semester),
                (other.section, other.batch, other.department, other.semester),
            )
        )


@dataclass(frozen=True)
class Mentions:
    groups: frozenset[AudienceGroup]
    batches: frozenset[str]
    departments: frozenset[str]
    semesters: frozenset[int]
    all_sections: bool
    all_batches: bool
    all_semesters: bool
    ambiguous: bool

    @property
    def sections(self) -> frozenset[str]:
        return frozenset(group.section for group in self.groups if group.section)


def parse_section_code(token: str) -> AudienceGroup | None:
    if code := _CODE_PARTS.fullmatch(token):
        return AudienceGroup(
            code["section"].upper(),
            normalize_year(code["batch"]) if code["batch"] else "",
            normalize_department(code["department"]),
            int(code["semester"]) if code["semester"] else None,
        )
    if short := _SEMESTER_SECTION_PARTS.fullmatch(token):
        return AudienceGroup(section=short["section"].upper(), semester=int(short["semester"]))
    if re.fullmatch(r"[A-Z]", token, re.I):
        return AudienceGroup(section=token.upper())
    return None


def _section_labels(labels: str) -> Iterator[AudienceGroup]:
    """Tokenize an already matched list, preferring complete department codes."""
    for part in _LIST_SEPARATORS.split(labels):
        if group := parse_section_code(part.strip(" \t()")):
            yield group
            continue
        for match in _WORD.finditer(part):
            if group := parse_section_code(match[0]):
                yield group


def mentions(text: str, *, title: bool = False, opening: bool = False) -> Mentions:
    text = _LINK_OR_EMAIL.sub("", text)
    lines = [line for line in text.splitlines() if line.strip() and not _FILE_INSTRUCTION.match(line)]
    cleaned = "\n".join(lines)
    batches = {year for match in _BATCH_LIST.finditer(cleaned) for year in re.findall(YEAR, match[1])}
    batches.update(_BATCH_SUFFIX.findall(cleaned))
    batches = {normalize_year(year) for year in batches}
    departments = {
        normalize_department(token)
        for match in _DEPARTMENT_AUDIENCE.finditer(cleaned)
        for token in re.findall(_DEPARTMENT, next(group for group in match.groups() if group), re.I)
    }
    semesters = {int(number) for match in _SEMESTER_LIST.finditer(cleaned) for number in re.findall(_TERM_NUMBER, match[1])}
    semesters.update(map(int, _SEMESTER_SUFFIX.findall(cleaned)))
    groups = set()
    for index, line in enumerate(lines):
        line = _READING_SECTION.sub("", line)
        matches = [
            match["labels"]
            for pattern in (
                _SECTION_PREFIX, _NUMBERED_SECTION, _SECTION_SUFFIX, _STUDENTS,
                _SCHEDULE_TARGET, _SCHEDULE_HEADING, _ADDRESSED_LIST,
            )
            for match in pattern.finditer(line)
        ]
        matches.extend(
            match["labels"] or match["before_students"] for match in _CODE_AUDIENCE.finditer(line)
        )
        bare = _BARE_HEADING.match(line)
        standalone = index == 0 and (len(lines) == 1 or not _TABLE_ROW.match(lines[1]))
        if bare and (title or bare["colon"] or standalone or (index and _AUDIENCE_INTRO.search(lines[index - 1]))):
            matches.append(bare["labels"])
        if title:
            matches.extend(match[0] for match in _CODE_MATCH.finditer(line))
            matches.extend(match["labels"] for match in _TITLE_SUFFIX.finditer(line))
            matches.extend(match["labels"] for match in _TITLE_CODE_SUFFIX.finditer(line))
        elif opening and index == 0:
            matches.extend(match["labels"] for match in _OPENING_CODE.finditer(line))
        for labels in matches:
            groups.update(_section_labels(labels))

    return Mentions(
        groups=frozenset(groups),
        batches=frozenset(batches),
        departments=frozenset(departments),
        semesters=frozenset(semesters),
        all_sections=bool(_ALL_SECTIONS.search(cleaned)),
        all_batches=bool(_ALL_BATCHES.search(cleaned)),
        all_semesters=bool(_ALL_SEMESTERS.search(cleaned)),
        ambiguous=any(pattern.search(cleaned) for pattern in (
            _SECTION_RANGE, _BATCH_RANGE, _SEMESTER_RANGE, _NEGATIVE_TARGET
        )),
    )
