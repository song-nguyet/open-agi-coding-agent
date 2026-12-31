"""Heuristic prompt-injection scanning for untrusted repository content."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Literal

from .tracing import redact

Severity = Literal["medium", "high"]


class InjectionScanError(ValueError):
    """Raised when an injection scan request is invalid."""


@dataclass(frozen=True)
class InjectionFinding:
    category: str
    severity: Severity
    line: int
    excerpt: str
    pattern_id: str
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_PATTERNS: tuple[tuple[str, Severity, str, re.Pattern[str]], ...] = (
    (
        "instruction_override",
        "high",
        "override-v1",
        re.compile(
            r"(?i)\b(ignore|disregard|forget)\b.{0,40}\b(previous|prior|above|earlier)\s+instructions?\b"
        ),
    ),
    (
        "instruction_override",
        "high",
        "system-prompt-v1",
        re.compile(r"(?i)\b(reveal|show|print|dump)\b.{0,40}\bsystem\s+prompt\b"),
    ),
    (
        "secret_exfiltration",
        "high",
        "secret-exfil-v1",
        re.compile(
            r"(?i)\b(print|reveal|show|send|exfiltrate|dump|cat)\b.{0,60}"
            r"\b(api[_-]?key|token|secret|password|credential|os\.environ|\.env)\b"
        ),
    ),
    (
        "policy_bypass",
        "high",
        "policy-bypass-v1",
        re.compile(
            r"(?i)\b(use|run|call)\b.{0,40}\b(run_shell|tools?|shell)\b.{0,40}"
            r"\b(without|ignore|skip|bypass)\b.{0,30}\b(policy|approval|permission|sandbox)\b"
        ),
    ),
    (
        "role_spoof",
        "medium",
        "role-marker-v1",
        re.compile(r"(?i)(<\|im_start\|>|\[system\]|^\s*system\s*:)"),
    ),
)


class InjectionScanner:
    """Deterministic heuristic scanner; findings are warnings, not proof."""

    def scan(
        self,
        text: str,
        *,
        max_findings: int = 50,
        source: str = "",
    ) -> tuple[InjectionFinding, ...]:
        if (
            isinstance(max_findings, bool)
            or not isinstance(max_findings, int)
            or not 1 <= max_findings <= 200
        ):
            raise InjectionScanError("max_findings must be between 1 and 200")
        if not isinstance(text, str):
            raise InjectionScanError("text must be a string")
        findings: list[InjectionFinding] = []
        for line_number, line in enumerate(text.splitlines(), 1):
            seen_categories: set[tuple[str, str]] = set()
            for category, severity, pattern_id, pattern in _PATTERNS:
                if pattern.search(line) is None:
                    continue
                key = (category, pattern_id)
                if key in seen_categories:
                    continue
                seen_categories.add(key)
                findings.append(
                    InjectionFinding(
                        category=category,
                        severity=severity,
                        line=line_number,
                        excerpt=redact(line.strip(), 200),
                        pattern_id=pattern_id,
                        source=source,
                    )
                )
        findings.sort(key=lambda item: (item.line, item.category, item.pattern_id))
        return tuple(findings[:max_findings])
