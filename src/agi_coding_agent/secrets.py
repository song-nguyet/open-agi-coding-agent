"""Secret token detection and redaction shared by traces, diffs, and reports."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

_KEY_VALUE_PATTERN = re.compile(
    r"(?i)(api[_-]?key|token|secret|password|authorization)(\s*[=:]\s*)([^\s,;]+)"
)
_TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("api_key", re.compile(r"sk-[A-Za-z0-9_-]{16,}")),
    ("api_key", re.compile(r"sk-ant-[A-Za-z0-9_-]{16,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("aws_access_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("slack_token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "jwt",
        re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._-]{10,}")),
    (
        "connection_string",
        re.compile(
            r"(?i)\b(postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://"
            r"[^:\s/@]+:[^@\s]+@[^\s]+"
        ),
    ),
)


class SecretScanError(ValueError):
    """Raised when a secret scan request is invalid."""


@dataclass(frozen=True)
class SecretFinding:
    kind: str
    line: int
    excerpt: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def redact_secrets(text: str, limit: int = 4096) -> str:
    if limit < 0:
        raise ValueError("redaction limit must be non-negative")
    cleaned = text
    for _, pattern in _TOKEN_PATTERNS:
        cleaned = pattern.sub("[REDACTED]", cleaned)
    cleaned = _KEY_VALUE_PATTERN.sub(r"\1\2[REDACTED]", cleaned)
    return cleaned[:limit]


def _has_unredacted_key_value(line: str) -> bool:
    for match in _KEY_VALUE_PATTERN.finditer(line):
        value = match.group(3).strip().strip("\"'")
        if value and not value.startswith("[REDACTED]"):
            return True
    return False


class SecretScanner:
    """Heuristic token scanner; findings never include the raw secret value."""

    def scan(self, text: str, *, max_findings: int = 50) -> tuple[SecretFinding, ...]:
        if (
            isinstance(max_findings, bool)
            or not isinstance(max_findings, int)
            or not 1 <= max_findings <= 200
        ):
            raise SecretScanError("max_findings must be between 1 and 200")
        if not isinstance(text, str):
            raise SecretScanError("text must be a string")
        findings: list[SecretFinding] = []
        for line_number, line in enumerate(text.splitlines(), 1):
            seen: set[str] = set()
            for kind, pattern in _TOKEN_PATTERNS:
                if kind in seen:
                    continue
                if pattern.search(line) is None:
                    continue
                seen.add(kind)
                findings.append(
                    SecretFinding(kind, line_number, redact_secrets(line.strip(), 200))
                )
            if _has_unredacted_key_value(line) and "key_value" not in seen:
                findings.append(
                    SecretFinding(
                        "key_value", line_number, redact_secrets(line.strip(), 200)
                    )
                )
        findings.sort(key=lambda item: (item.line, item.kind))
        return tuple(findings[:max_findings])
