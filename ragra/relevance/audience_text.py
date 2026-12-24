"""Recognize audience wording used in Classroom post titles and bodies."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

YEAR = r"(?:20\d{2}|\d{2})"

_DEPARTMENT = r"(?:BS)?(?:CS|SE|AI|DS|CY|EE|BBA|BA|AF)"
_CODE = rf"{_DEPARTMENT}[ \t-]*(?:{YEAR}[ \t-]+|[1-8][ \t-]*)?[A-Z](?![\w-])"
_CLEAR_CODE = rf"{_DEPARTMENT}(?:[ \t-]+|(?=[1-8]))(?:{YEAR}[ \t-]+|[1-8][ \t-]*)?[A-Z](?![\w-])"
_CODE_MATCH = re.compile(rf"(?<![\w-]){_CLEAR_CODE}", re.I)
_CODE_PARTS = re.compile(
    rf"{_DEPARTMENT}[ \t-]*(?:(?P<batch>{YEAR})[ \t-]+|[1-8][ \t-]*)?(?P<section>[A-Z])",
    re.I,
)
_LABEL = rf"(?:{_CODE}|[A-Z](?![\w-]))"
_UPPER_LABEL = rf"(?:{_CODE}|(?-i:[A-Z])(?![\w-]))"
# Lowercase single letters are allowed after an explicit separator. A bare
# space joins uppercase letters or section codes, rather than ordinary words.
_JOINED_LABEL = rf"(?:[ \t]*(?:,|&|/|\band\b)[ \t]*{_LABEL}|[ \t]+{_UPPER_LABEL})"
_LABELS = rf"{_LABEL}{_JOINED_LABEL}*"
_MULTI = rf"{_UPPER_LABEL}{_JOINED_LABEL}+"
_SECTION_WORD = r"sec(?:tion)?s?\.?"
_SECTION_PREFIX = re.compile(rf"\b{_SECTION_WORD}[ \t:\-]+(?P<labels>{_LABELS})", re.I)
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
_WORD = re.compile(rf"(?<![\w-]){_LABEL}", re.I)
_BATCH_LIST = re.compile(
    rf"\bbatch(?:es)?[ \t:#-]+(['’]?{YEAR}(?:\s*(?:,|&|/|\band\b)\s*['’]?{YEAR})*)\b", re.I
)
_BATCH_SUFFIX = re.compile(rf"\b({YEAR})(?:st|nd|rd|th)?\s+batch\b", re.I)
_BATCH_RANGE = re.compile(rf"\bbatch(?:es)?[ \t:#-]+['’]?{YEAR}\s*(?:[-–]|\bto\b)\s*['’]?{YEAR}\b", re.I)
_ALL_BATCHES = re.compile(r"\ball\s+batches\b", re.I)
_ALL_SECTIONS = re.compile(r"\ball\s+sections?\b", re.I)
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


@dataclass(frozen=True)
class Mentions:
    sections: frozenset[str]
    batches: frozenset[str]
    all_sections: bool
    all_batches: bool
    ambiguous: bool


def _section_labels(labels: str) -> Iterator[tuple[str, str | None]]:
    """Tokenize an already matched list, preferring complete department codes."""
    for part in _LIST_SEPARATORS.split(labels):
        for match in _WORD.finditer(part):
            token = match[0]
            code = _CODE_PARTS.fullmatch(token)
            if code:
                year = normalize_year(code["batch"]) if code["batch"] else None
                yield code["section"].upper(), year
            elif len(token) == 1:
                yield token.upper(), None


def mentions(text: str, *, title: bool = False, opening: bool = False) -> Mentions:
    text = _LINK_OR_EMAIL.sub("", text)
    lines = [line for line in text.splitlines() if line.strip() and not _FILE_INSTRUCTION.match(line)]
    cleaned = "\n".join(lines)
    batches = {year for match in _BATCH_LIST.finditer(cleaned) for year in re.findall(YEAR, match[1])}
    batches.update(_BATCH_SUFFIX.findall(cleaned))
    batches = {normalize_year(year) for year in batches}
    sections = set()
    for index, line in enumerate(lines):
        line = _READING_SECTION.sub("", line)
        matches = [
            match["labels"]
            for pattern in (
                _SECTION_PREFIX, _SECTION_SUFFIX, _STUDENTS, _SCHEDULE_TARGET, _SCHEDULE_HEADING, _ADDRESSED_LIST
            )
            for match in pattern.finditer(line)
        ]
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
            for section, batch in _section_labels(labels):
                sections.add(section)
                if batch:
                    batches.add(batch)

    return Mentions(
        sections=frozenset(sections),
        batches=frozenset(batches),
        all_sections=bool(_ALL_SECTIONS.search(cleaned)),
        all_batches=bool(_ALL_BATCHES.search(cleaned)),
        ambiguous=bool(_SECTION_RANGE.search(cleaned) or _BATCH_RANGE.search(cleaned) or _NEGATIVE_TARGET.search(cleaned)),
    )
