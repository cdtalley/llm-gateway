"""PII redaction: precise regexes for structured identifiers plus a lightweight rule-based NER.

Design goals, in order: (1) never let a secret or government/financial identifier reach a
provider or the cache, (2) keep prompts readable so the model can still answer, (3) stay fast
and dependency-free. This is *not* a substitute for a trained NER model such as Presidio for
free-text names: the NER-lite layer is cue- and gazetteer-based and misses names with no cue.
``benchmarks/pii_eval.py`` measures exactly how much it catches on a small labeled set.

Redaction replaces each distinct value with a stable tag such as ``[EMAIL_1]``. The
mapping stays in memory for the life of the request so the original values can be restored in
the response for the caller who sent them. Raw values are never logged or cached.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from llm_gateway.models import Message

# Types whose presence can make a tenant in "block" mode reject the request outright.
SENSITIVE_TYPES = frozenset({"SSN", "CREDIT_CARD", "API_KEY", "JWT", "PASSWORD"})

# Lower number wins when two detections overlap.
_PRIORITY = {
    "CREDIT_CARD": 0, "SSN": 1, "API_KEY": 2, "JWT": 3, "PASSWORD": 4, "EMAIL": 5,
    "IPV4": 6, "PHONE": 7, "DOB": 8, "ADDRESS": 9, "PERSON": 10, "ORG": 11,
}  # fmt: skip


@dataclass(frozen=True)
class Entity:
    type: str
    start: int
    end: int
    text: str
    source: str  # "regex" or "ner"


_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
_SSN = re.compile(r"(?<![\d-])(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?![\d-])")
_SSN_CTX = re.compile(r"(?i)\bssn\b[^\d\n]{0,12}(\d{9})(?!\d)")
_CARD = re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])")
_IPV4 = re.compile(
    r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"
)
_API_KEY = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|sk_(?:live|test)_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}"
    r"|gh[pousr]_[A-Za-z0-9]{30,}|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35})\b"
)
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_PASSWORD = re.compile(r"(?i)\b(?:password|passwd|pwd|secret|api[_ ]?key)\s*(?:is|[:=])\s*(\S{4,})")
# Formatted phone numbers: separators, parentheses or a leading +. Bare digit runs are only
# treated as phone numbers when a cue word precedes them (see _PHONE_CUE).
_PHONE = re.compile(
    r"(?<![\w-])(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?![\w-])"
    r"|(?<![\w-])\+\d{1,3}(?:[\s.-]?\d{2,4}){2,4}(?![\w-])"
)
_PHONE_BARE = re.compile(
    r"(?i)\b(?:phone|call|tel|telephone|mobile|cell|text)\b[^\d\n]{0,15}(\d{10})(?!\d)"
)
_DOB = re.compile(
    r"(?i)\b(?:dob|date of birth|born(?: on)?)\b[:\s]*"
    r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|[A-Z][a-z]+ \d{1,2},? \d{4})"
)
_STREET_SUFFIX = (
    r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr|Court|Ct|Way|Place|Pl)"
)
_ADDRESS = re.compile(rf"\b\d{{1,5}}\s+(?:[A-Z][a-z]+\.?\s+){{1,3}}{_STREET_SUFFIX}\b\.?")

_NAME = r"[A-Z][a-z]{1,}(?:[ -][A-Z][a-z]+){0,2}"
_HONORIFIC = re.compile(rf"\b(?:Mr|Mrs|Ms|Miss|Dr|Prof)\.?\s+({_NAME})")
_INTRO = re.compile(rf"(?i:\b(?:my name is|call me|name:|signed,?|this is)\s+)({_NAME})")
_INTRO_I_AM = re.compile(rf"\b(?:I am|I'm|I\u2019m)\s+({_NAME})")
_GREETING = re.compile(
    rf"(?i:\b(?:dear|hi|hello|hey|thanks|thank you|regards,?|sincerely,?)\s+)({_NAME})"
)
_ORG = re.compile(
    r"\b((?:[A-Z][\w&-]+\s+){1,3}(?:Inc|LLC|Corp|Corporation|Ltd|GmbH|Co|Company|LLP|PLC))\b\.?"
)

# Words that look like names after a cue ("I am Happy", "Hi Team") but are not.
_NOT_NAMES = frozenset(
    """
    team there all everyone everybody support sir madam folks happy sorry glad sure ready
    looking trying writing calling interested concerned afraid unable available using
    working hoping wondering curious here back new the a an please thanks thank customer
    service help desk admin sales billing hr it
    """.split()  # noqa: SIM905
)
_ORG_LEADING_STOP = frozenset(
    """
    Contact Please Email From To Ask Call At The Our With For Send Tell Meet About Visit
    """.split()  # noqa: SIM905
)
# Common first names. Names that double as ordinary words (Will, Mark, Grace, May, ...) are left
# out on purpose: a lone "Will" is far more likely a verb than a person.
_FIRST_NAMES = frozenset(
    """
    james john robert michael william david richard joseph thomas charles christopher daniel
    matthew anthony donald steven paul andrew joshua kenneth kevin brian george timothy
    ronald jason edward jeffrey ryan jacob gary nicholas eric jonathan stephen larry justin
    scott brandon benjamin samuel gregory alexander patrick frank raymond jack dennis jerry
    tyler aaron jose adam nathan henry douglas zachary peter kyle ethan walter noah jeremy
    christian mary patricia jennifer linda elizabeth barbara susan jessica sarah karen lisa
    nancy betty margaret sandra ashley kimberly emily donna michelle carol amanda dorothy
    melissa deborah stephanie rebecca sharon laura cynthia kathleen amy angela shirley anna
    brenda pamela emma nicole helen samantha katherine christine debra rachel carolyn janet
    maria heather diane olivia julie joyce victoria kelly christina lauren joan evelyn
    judith megan cheryl andrea hannah jacqueline martha gloria teresa sara janice marie
    julia kathryn priya rahul amit wei li chen yuki hiroshi carlos juan luis miguel sofia
    isabella fatima mohammed ahmed
    """.split()  # noqa: SIM905
)
_CAPITALIZED = re.compile(r"\b[A-Z][a-z]{2,}\b")


def luhn_valid(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _find_regex(text: str) -> Iterable[Entity]:
    for match in _CARD.finditer(text):
        digits = re.sub(r"\D", "", match.group())
        if 13 <= len(digits) <= 19 and luhn_valid(digits):
            yield Entity("CREDIT_CARD", match.start(), match.end(), match.group(), "regex")
    for match in _SSN.finditer(text):
        yield Entity("SSN", match.start(), match.end(), match.group(), "regex")
    for match in _SSN_CTX.finditer(text):
        yield Entity("SSN", match.start(1), match.end(1), match.group(1), "regex")
    for pattern, kind in ((_API_KEY, "API_KEY"), (_JWT, "JWT"), (_EMAIL, "EMAIL"), (_IPV4, "IPV4")):
        for match in pattern.finditer(text):
            yield Entity(kind, match.start(), match.end(), match.group(), "regex")
    for match in _PASSWORD.finditer(text):
        yield Entity("PASSWORD", match.start(1), match.end(1), match.group(1), "regex")
    for match in _PHONE.finditer(text):
        digits = re.sub(r"\D", "", match.group())
        if 10 <= len(digits) <= 15:
            yield Entity("PHONE", match.start(), match.end(), match.group(), "regex")
    for match in _PHONE_BARE.finditer(text):
        yield Entity("PHONE", match.start(1), match.end(1), match.group(1), "regex")
    for match in _DOB.finditer(text):
        yield Entity("DOB", match.start(1), match.end(1), match.group(1), "regex")
    for match in _ADDRESS.finditer(text):
        yield Entity("ADDRESS", match.start(), match.end(), match.group().rstrip("."), "regex")


def _clean_name(raw: str) -> str | None:
    tokens = raw.replace("-", " ").split()
    kept: list[str] = []
    for token in tokens:
        if token.lower() in _NOT_NAMES:
            break
        kept.append(token)
    if not kept:
        return None
    return " ".join(kept)


def _find_ner(text: str) -> Iterable[Entity]:
    for pattern, strict in (
        (_HONORIFIC, False),
        (_INTRO, False),
        (_INTRO_I_AM, False),
        (_GREETING, True),
    ):
        for match in pattern.finditer(text):
            raw = match.group(1)
            cleaned = _clean_name(raw)
            if cleaned is None:
                continue
            # Greetings and "I am X" are ambiguous: require a known first name.
            first = cleaned.split()[0].lower()
            if (strict or pattern is _INTRO_I_AM) and first not in _FIRST_NAMES:
                continue
            start = match.start(1)
            yield Entity(
                "PERSON", start, start + len(cleaned), text[start : start + len(cleaned)], "ner"
            )
    for match in _CAPITALIZED.finditer(text):
        if match.group().lower() not in _FIRST_NAMES:
            continue
        end = match.end()
        # Extend over up to two following capitalized surname tokens.
        tail = re.match(r"(?:\s[A-Z][a-z]+){1,2}", text[end:])
        if tail:
            candidate = tail.group()
            surname_tokens = [t for t in candidate.split() if t.lower() not in _NOT_NAMES]
            if surname_tokens:
                end += len(" " + " ".join(surname_tokens))
        yield Entity("PERSON", match.start(), end, text[match.start() : end], "ner")
    for match in _ORG.finditer(text):
        words = match.group(1).split()
        while words and words[0] in _ORG_LEADING_STOP:
            words.pop(0)
        if len(words) < 2:
            continue
        phrase = " ".join(words)
        start = match.start(1) + match.group(1).index(phrase)
        yield Entity("ORG", start, start + len(phrase), phrase, "ner")


def detect(text: str, *, ner: bool = True) -> list[Entity]:
    """Return non-overlapping entities, preferring higher-priority types, then longer spans."""
    candidates = list(_find_regex(text))
    if ner:
        candidates.extend(_find_ner(text))
    candidates.sort(key=lambda e: (_PRIORITY[e.type], -(e.end - e.start), e.start))
    taken: list[Entity] = []
    for entity in candidates:
        if all(entity.end <= other.start or entity.start >= other.end for other in taken):
            taken.append(entity)
    return sorted(taken, key=lambda e: e.start)


@dataclass
class RedactionResult:
    messages: tuple[Message, ...]
    mapping: dict[str, str]  # tag -> original value
    counts: Counter[str]  # entity type -> number of occurrences

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    @property
    def found_sensitive(self) -> bool:
        return any(kind in SENSITIVE_TYPES for kind in self.counts)


_TAG = re.compile(r"\[([A-Z_0-9]+?_\d+)\]")


class Redactor:
    def __init__(self, *, ner: bool = True) -> None:
        self.ner = ner

    def redact_text(self, text: str, ctx: _Context) -> str:
        entities = detect(text, ner=self.ner)
        if not entities:
            return text
        out: list[str] = []
        cursor = 0
        for entity in entities:
            out.append(text[cursor : entity.start])
            out.append(ctx.tag(entity))
            cursor = entity.end
        out.append(text[cursor:])
        return "".join(out)

    def redact_messages(self, messages: Iterable[Message]) -> RedactionResult:
        ctx = _Context()
        redacted = tuple(Message(m.role, self.redact_text(m.content, ctx)) for m in messages)
        return RedactionResult(redacted, ctx.mapping(), ctx.counts)


class _Context:
    """Assigns one stable tag per distinct (type, value) within a request."""

    def __init__(self) -> None:
        self._by_value: dict[tuple[str, str], str] = {}
        self._originals: dict[str, str] = {}
        self._next: Counter[str] = Counter()
        self.counts: Counter[str] = Counter()

    def tag(self, entity: Entity) -> str:
        key = (entity.type, entity.text.lower())
        self.counts[entity.type] += 1
        if key not in self._by_value:
            self._next[entity.type] += 1
            name = f"[{entity.type}_{self._next[entity.type]}]"
            self._by_value[key] = name
            self._originals[name] = entity.text
        return self._by_value[key]

    def mapping(self) -> dict[str, str]:
        return dict(self._originals)


def restore(text: str, mapping: dict[str, str]) -> str:
    """Put original values back for tags the caller sent. Unknown ones are left as is."""
    if not mapping:
        return text
    return _TAG.sub(lambda m: mapping.get(m.group(0), m.group(0)), text)
