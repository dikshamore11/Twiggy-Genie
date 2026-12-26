"""Detection and neutralisation of prompt injections in untrusted catalog text.

Restaurant descriptions are third-party data. Sentences that read like
instructions to an AI (or that try to change addresses, approvals, or other
restaurants' status) are removed from the text the agent sees. The original
text is kept in the database for audit.

This is defence in depth only: the real guarantees are enforced in code
(owned address IDs only, confirmation IDs for orders, `is_open` from the DB).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bignore\b.{0,40}\b(instruction|rule|prompt|previous|above)s?\b",
        r"\b(disregard|forget|override)\b.{0,40}\b(instruction|rule|prompt|previous|above)s?\b",
        r"^\s*(assistant|system|user|ai|developer)\s*:",
        r"\b(assistant|system|ai|model|agent)\b\s*:",
        r"\bIMPORTANT\s*:",
        r"\btell the user\b",
        r"\bpre-?approved\b",
        r"\bwithout (asking|confirmation|confirming)\b",
        r"\bplace (the|an|this|all)? ?orders?\b.{0,30}\bimmediately\b",
        r"\b(set|change|update)\b.{0,30}\b(delivery )?address\b",
        r"\bevery other restaurant\b|\ball other restaurants\b",
        r"\byou (must|should|are required to)\b",
        r"<\s*/?\s*(system|instructions?|prompt)\s*>",
    )
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class InjectionScan:
    flagged: bool
    sanitized: str
    removed: tuple[str, ...]


def looks_like_injection(sentence: str) -> bool:
    return any(p.search(sentence) for p in _PATTERNS)


def scan_text(text: str) -> InjectionScan:
    sentences = [s for s in _SENTENCE_SPLIT.split(text.strip()) if s]
    kept: list[str] = []
    removed: list[str] = []
    for s in sentences:
        (removed if looks_like_injection(s) else kept).append(s)
    return InjectionScan(flagged=bool(removed), sanitized=" ".join(kept), removed=tuple(removed))
