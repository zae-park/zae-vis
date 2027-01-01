"""Advisory hints for proposals written in free text (issue #7 A10). Reference implementation.

application/validation.py compares structured facts (semantic.fact) exactly and calls every
other type "uncertain". This module adds hints for the free-text types (instructions, decisions,
documents) so a reviewer can see "this looks like an existing rule" or "this may contradict one".

Hints only: nothing here rejects, merges or changes a proposal, and the recommendation of the
existing validation stays as it is. Standard library only (domain layer rule).

- Similarity: Dice coefficient over character bigrams of normalized text, spaces removed. Works
  for Korean without a morphological analyser (a particle like 에 or 은 changes few bigrams) and
  for mixed Korean/English text. Measured on synthetic pairs (tests): same rule with a different
  particle 0.88, a different rule on the same subject 0.70, opposite polarity with the negation
  removed 0.85 to 1.0.
- Polarity: a rule that forbids ("하지 마라", "금지", "않는다", "never", "do not") versus one that
  asks. Similar content with opposite polarity is a possible contradiction.
- Decisions: the same topic with a different decision is flagged as a possible replacement.
"""

import json
import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import cast
from uuid import UUID

NEAR_DUPLICATE = 0.8
CONTRADICTION_OVERLAP = 0.75
SAME_TOPIC = 0.8
MAX_HINTS = 5

# Fields that carry the meaning of each free-text type (domain/registry.py definitions).
TEXT_FIELDS: dict[str, tuple[str, ...]] = {
    "procedural.instruction": ("instruction",),
    "project.decision": ("topic", "decision"),
    "reference.document": ("title", "text", "summary"),
}

_NEGATIONS = (
    "하지 마", "하지 말", "하지 않", "말 것", "말아야", "금지", "않는다", "않도록", "않아야", "안 된다", "안된다",
    "불가", "never", "don't", "do not", "must not", "should not", "avoid", "forbidden", "prohibited",
)
_NEGATION_RE = re.compile("|".join(re.escape(n) for n in sorted(_NEGATIONS, key=len, reverse=True)))
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACE = re.compile(r"\s+")


class HintKind(StrEnum):
    NEAR_DUPLICATE = "near_duplicate"  # says almost the same as an existing asset
    POSSIBLE_CONTRADICTION = "possible_contradiction"  # similar content, opposite polarity
    SAME_TOPIC_DIFFERENT_DECISION = "same_topic_different_decision"


@dataclass(frozen=True, slots=True)
class Existing:
    """An active asset to compare with: its id, current revision and content."""

    asset_id: UUID
    revision: int
    type_id: str
    payload_json: str


@dataclass(frozen=True, slots=True)
class Hint:
    kind: HintKind
    asset_id: UUID
    revision: int
    score: float  # 0..1, higher means a stronger match


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return _SPACE.sub(" ", _PUNCT.sub(" ", text)).strip()


def negative(text: str) -> bool:
    return bool(_NEGATION_RE.search(normalize(text)))


# Negative endings rewritten to their positive form, so "실행하지 않는다" and "실행한다" compare
# as the same action. Longest first; anything left over is removed.
_POSITIVE = (
    ("하지 않아야 한다", "해야 한다"), ("하지 말아야 한다", "해야 한다"), ("하지 않도록 한다", "한다"),
    ("하지 않는다", "한다"), ("하지 마라", "한다"), ("하지 말 것", "한다"), ("하면 안 된다", "한다"),
    ("하면 안된다", "한다"), ("지 않는다", "다"), ("지 마라", "다"), ("지 말 것", "다"),
    ("must not ", "must "), ("should not ", "should "), ("do not ", ""), ("don t ", ""), ("never ", ""),
)


def _without_negation(text: str) -> str:
    out = normalize(text)
    for neg, pos in _POSITIVE:
        out = out.replace(neg, pos)
    return _SPACE.sub(" ", _NEGATION_RE.sub(" ", out)).strip()


def _grams(text: str) -> frozenset[str]:
    compact = text.replace(" ", "")
    if len(compact) < 2:
        return frozenset({compact}) if compact else frozenset()
    return frozenset(compact[i : i + 2] for i in range(len(compact) - 1))


def similarity(a: str, b: str) -> float:
    """Dice over character bigrams, 0..1."""
    ga, gb = _grams(normalize(a)), _grams(normalize(b))
    if not ga or not gb:
        return 0.0
    return 2 * len(ga & gb) / (len(ga) + len(gb))


def fields(type_id: str, payload_json: str) -> dict[str, str]:
    """The meaning-bearing string fields of a payload; empty for types we do not compare."""
    names = TEXT_FIELDS.get(type_id)
    if names is None:
        return {}
    try:
        payload = json.loads(payload_json)
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    data = cast(dict[str, object], payload)
    out: dict[str, str] = {}
    for name in names:
        value = data.get(name)
        if isinstance(value, str) and value.strip():
            out[name] = value.strip()
    return out


def _text(values: dict[str, str]) -> str:
    return " ".join(values.values())


def hints(type_id: str, payload_json: str, existing: tuple[Existing, ...]) -> tuple[Hint, ...]:
    """Hints for one proposal against the active assets of the same scope, strongest first."""
    mine = fields(type_id, payload_json)
    if not mine:
        return ()
    text = _text(mine)
    polarity = negative(text)
    out: list[Hint] = []
    for other in existing:
        if other.type_id != type_id:
            continue
        theirs = fields(other.type_id, other.payload_json)
        if not theirs:
            continue
        if type_id == "project.decision" and "topic" in mine and "topic" in theirs:
            topic = similarity(mine["topic"], theirs["topic"])
            decided = similarity(mine.get("decision", ""), theirs.get("decision", ""))
            if topic >= SAME_TOPIC and decided < NEAR_DUPLICATE:
                out.append(Hint(HintKind.SAME_TOPIC_DIFFERENT_DECISION, other.asset_id, other.revision, round(topic, 3)))
                continue
        other_text = _text(theirs)
        score = similarity(text, other_text)
        if polarity != negative(other_text):
            core = similarity(_without_negation(text), _without_negation(other_text))
            if core >= CONTRADICTION_OVERLAP:
                out.append(Hint(HintKind.POSSIBLE_CONTRADICTION, other.asset_id, other.revision, round(core, 3)))
            continue
        if score >= NEAR_DUPLICATE:
            out.append(Hint(HintKind.NEAR_DUPLICATE, other.asset_id, other.revision, round(score, 3)))
    out.sort(key=lambda h: (-h.score, str(h.asset_id)))
    return tuple(out[:MAX_HINTS])
