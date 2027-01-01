"""Masking and size limits for automatically captured text (issue #7 A2, #6 decision 1).

Reference implementation, not wired into any collector yet. Explicit user input keeps the
stricter P6-02 rule (infrastructure/collector_input.screen rejects text that looks secret);
automatic capture cannot drop a whole session, so it masks instead.

Only the standard library is used (domain layer rule). The only way to obtain a Sanitized
value is sanitize(): storage code that accepts Sanitized cannot receive raw text by mistake.
Reports name rules and counts, never the masked values.
"""

import hashlib
import hmac
import math
import re
import secrets
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import IntEnum

type Replacement = str | Callable[[re.Match[str]], str]


@dataclass(frozen=True, slots=True)
class Rule:
    name: str
    pattern: re.Pattern[str]
    replacement: Replacement


def _rule(name: str, pattern: str, replacement: Replacement, flags: int = 0) -> Rule:
    return Rule(name, re.compile(pattern, flags), replacement)


def _key_value(match: re.Match[str]) -> str:
    key, sep, quote, value = match.group(1), match.group(2), match.group(3), match.group(4)
    if "***" in value:
        return match.group(0)
    return f"{key}{sep}{quote}***{quote}"


# Ported from the legacy server/src/redact.ts RULES (2026-11-26) and kept in the same order:
# specific token shapes first, then generic key=value, then URL credentials.
BUILTIN_RULES: tuple[Rule, ...] = (
    _rule(
        "private-key",
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----",
        "[PRIVATE KEY]",
    ),
    _rule("bearer", r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}", r"\1 ***"),
    _rule("jwt", r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}", "jwt***"),
    _rule("zaevis-agent", r"\bzae_agent_[A-Za-z0-9_-]{8,}", "zae_agent_***"),
    _rule("sk", r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}", "sk-***"),
    _rule("stripe", r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}", "stripe***"),
    _rule("github", r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})", "gh_***"),
    _rule("gitlab", r"\bglpat-[A-Za-z0-9_-]{20,}", "glpat-***"),
    _rule("npm", r"\bnpm_[A-Za-z0-9]{30,}\b", "npm_***"),
    _rule("aws", r"\bAKIA[0-9A-Z]{16}\b", "AKIA***"),
    _rule("slack", r"\bxox[abprs]-[A-Za-z0-9-]{10,}", "xox-***"),
    _rule("slack-webhook", r"(hooks\.slack\.com/services/)[A-Za-z0-9/_-]{20,}", r"\1***"),
    _rule("discord-webhook", r"(discord(?:app)?\.com/api/webhooks/\d+/)[A-Za-z0-9_-]{20,}", r"\1***"),
    _rule("telegram", r"\b(\d{8,10}):[A-Za-z0-9_-]{35}\b", r"\1:***"),
    _rule("databricks", r"\bdapi[0-9a-f]{32}\b", "dapi***"),
    _rule("google", r"\bAIza[0-9A-Za-z_-]{35}\b", "AIza***"),
    _rule("google-oauth", r"\bya29\.[A-Za-z0-9_-]{20,}", "ya29.***"),
    _rule("huggingface", r"\bhf_[A-Za-z0-9]{20,}\b", "hf_***"),
    _rule("mysql-p", r"(\bmysql(?:dump|admin)?\b[^\n]*?\s-p)([^\s'\"]{3,})", r"\1***"),
    _rule(
        "key-value",
        r"\b([A-Za-z0-9_.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|"
        r"private[_-]?key|credential)[A-Za-z0-9_.-]*)(\s*[=:]\s*|\s+)([\"']?)([^\s\"']{4,})\3",
        _key_value,
        re.IGNORECASE,
    ),
    _rule("url-password", r"(//[^/\s:@]+):([^/\s@*]{3,})@", r"\1:***@"),
)

_CANDIDATE = re.compile(r"[A-Za-z0-9+/_=-]{32,}")
_HEX = re.compile(r"[0-9a-fA-F]+")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
ENTROPY_NAME = "high-entropy"
ENTROPY_BITS = 4.3  # bits per character; base64 secrets sit near 5.5, English words far below


def _entropy(token: str) -> float:
    counts = Counter(token)
    return -sum(n / len(token) * math.log2(n / len(token)) for n in counts.values())


def _looks_random(token: str) -> bool:
    # Pure hex (git SHAs, digests) is common and useful in work logs; its entropy tops out at 4.0.
    if _HEX.fullmatch(token) or "***" in token:
        return False
    classes = sum(bool(re.search(p, token)) for p in (r"[a-z]", r"[A-Z]", r"[0-9]"))
    return classes >= 3 and _entropy(token) >= ENTROPY_BITS


class SizeClass(IntEnum):
    """How much of one captured text to keep, in UTF-8 bytes (ai-memory caps, issue #7 A2)."""

    PROMPT = 16 * 1024  # user prompts, compaction summaries
    EXCERPT = 2 * 1024  # tool output, notifications, assistant text (opt-in)


MAX_INPUT_BYTES = 64 * 1024  # larger single inputs are refused before any matching
MAX_CUSTOM_PATTERNS = 32
MAX_PATTERN_LENGTH = 200


class TooLarge(ValueError):
    def __init__(self) -> None:
        super().__init__("LIMIT")


@dataclass(frozen=True, slots=True)
class SanitizePolicy:
    """revision goes into collector Stage.redaction_revision; bump it when rules change."""

    revision: int = 1
    custom: tuple[Rule, ...] = ()
    entropy: bool = True

    @staticmethod
    def with_custom(patterns: tuple[str, ...], revision: int = 1, entropy: bool = True) -> "SanitizePolicy":
        """User patterns: masked as "[CUSTOM]". Bounded in count and length; invalid ones are refused."""
        if len(patterns) > MAX_CUSTOM_PATTERNS:
            raise ValueError("LIMIT")
        rules: list[Rule] = []
        for index, text in enumerate(patterns):
            if not text or len(text) > MAX_PATTERN_LENGTH:
                raise ValueError("INVALID")
            try:
                compiled = re.compile(text)
            except re.error as error:
                raise ValueError("INVALID") from error
            rules.append(Rule(f"custom-{index + 1}", compiled, "[CUSTOM]"))
        return SanitizePolicy(revision, tuple(rules), entropy)


DEFAULT_POLICY = SanitizePolicy()


@dataclass(frozen=True, slots=True)
class SanitizeReport:
    """What sanitize() did. Rule names and counts only."""

    policy_revision: int
    masked: tuple[tuple[str, int], ...]
    removed_controls: int
    original_bytes: int
    kept_bytes: int
    omitted_bytes: int  # bytes of masked text left out by the size cut

    @property
    def truncated(self) -> bool:
        return self.omitted_bytes > 0

    def count(self, rule: str) -> int:
        return dict(self.masked).get(rule, 0)


# A per-process key: the seal binds a Sanitized value to the exact text and report that
# sanitize() produced, so dataclasses.replace() or a hand-built value with other text fails.
# This guards against mistakes, not against code that deliberately reaches into this module.
_SEAL_KEY = secrets.token_bytes(32)


def _seal(text: str, report: SanitizeReport) -> str:
    material = repr((text, report)).encode()
    return hmac.new(_SEAL_KEY, material, hashlib.sha256).hexdigest()


@dataclass(frozen=True, slots=True)
class Sanitized:
    """Text that passed sanitize(). Constructing or altering it any other way raises TypeError."""

    text: str
    report: SanitizeReport
    seal: str = field(default="", repr=False, compare=False)

    def __post_init__(self) -> None:
        if not hmac.compare_digest(self.seal, _seal(self.text, self.report)):
            raise TypeError("use sanitize()")


def _apply(text: str, rules: tuple[Rule, ...], hits: Counter[str]) -> str:
    for rule in rules:
        count = 0

        def replace(match: re.Match[str], rule: Rule = rule) -> str:
            nonlocal count
            out = rule.replacement(match) if callable(rule.replacement) else match.expand(rule.replacement)
            if out != match.group(0):
                count += 1
            return out

        text = rule.pattern.sub(replace, text)
        if count:
            hits[rule.name] += count
    return text


def _mask_entropy(text: str, hits: Counter[str]) -> str:
    def replace(match: re.Match[str]) -> str:
        if _looks_random(match.group(0)):
            hits[ENTROPY_NAME] += 1
            return "[HIGH_ENTROPY]"
        return match.group(0)

    return _CANDIDATE.sub(replace, text)


def _cut(text: str, limit: int) -> tuple[str, int]:
    """Keep the first and last halves within limit UTF-8 bytes, cutting only on character boundaries.

    Returns the kept text and how many bytes of the input were left out.
    """
    data = text.encode()
    if len(data) <= limit:
        return text, 0
    omitted = len(data)
    head = tail = note = ""
    for _ in range(3):  # the note's own length changes what fits; settle in a few rounds
        note = f"\n[... {omitted} bytes omitted ...]\n"
        room = max(0, limit - len(note.encode()))
        head = data[: room // 2].decode(errors="ignore")
        tail = data[len(data) - (room - room // 2) :].decode(errors="ignore")
        omitted = len(data) - len(head.encode()) - len(tail.encode())
    note = f"\n[... {omitted} bytes omitted ...]\n"
    return f"{head}{note}{tail}", omitted


def sanitize(text: str, size: SizeClass = SizeClass.PROMPT, policy: SanitizePolicy = DEFAULT_POLICY) -> Sanitized:
    """Mask secrets, drop control characters, then cut to size. Idempotent for a fixed policy.

    Masking runs on the whole text before cutting, so a secret is never split across the cut
    into a shape the rules no longer recognise.
    """
    original = len(text.encode())
    if original > MAX_INPUT_BYTES:
        raise TooLarge()
    hits: Counter[str] = Counter()
    clean, removed = _CONTROL.subn("", text)
    clean = _apply(clean, BUILTIN_RULES + policy.custom, hits)
    if policy.entropy:
        clean = _mask_entropy(clean, hits)
    kept, omitted = _cut(clean, int(size))
    report = SanitizeReport(
        policy_revision=policy.revision,
        masked=tuple(sorted(hits.items())),
        removed_controls=removed,
        original_bytes=original,
        kept_bytes=len(kept.encode()),
        omitted_bytes=omitted,
    )
    return Sanitized(kept, report, _seal(kept, report))


def find_secrets(text: str, policy: SanitizePolicy = DEFAULT_POLICY) -> dict[str, int]:
    """Rule names and counts that would fire, for scans of already stored text (no values)."""
    if len(text.encode()) > MAX_INPUT_BYTES:
        raise TooLarge()
    hits: Counter[str] = Counter()
    masked = _apply(_CONTROL.sub("", text), BUILTIN_RULES + policy.custom, hits)
    if policy.entropy:
        _mask_entropy(masked, hits)
    return dict(hits)
