"""Deterministic normalisation and signal extraction for CI logs.

This module never calls an LLM and never executes log content. It treats every
line as untrusted data and extracts *observations* (test failures, compiler
errors, exit codes, timeout/OOM/network/auth indicators) that later phases use
to classify a failure and build evidence.

Input is expected to be the redacted, terminal-sanitised artifact produced by
``app.security.redaction`` (stored logs always are). Markers such as
``##[add-mask]`` never copy their payload into output.

Bounds:

- at most ``max_lines`` lines are inspected (default from settings);
- each line is capped at ``max_line_chars`` characters;
- at most ``max_signals`` signals are collected;
- section names are capped and the section stack has a fixed depth.

All regular expressions are linear-time patterns over a bounded line, with no
nested quantifiers.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from datetime import UTC, datetime

DEFAULT_MAX_LINES = 200_000
DEFAULT_MAX_LINE_CHARS = 16_384
DEFAULT_MAX_SIGNALS = 500
MAX_EXCERPT_CHARS = 300
MAX_SECTIONS = 1_000
MAX_SECTION_DEPTH = 64
MAX_SECTION_NAME_CHARS = 255

_TIMESTAMP_PREFIX = re.compile(
    r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?Z)[ \t]?(?P<rest>.*)$"
)
_MARKER = re.compile(r"^##\[(?P<name>[A-Za-z][A-Za-z0-9-]{0,31})\](?P<rest>.*)$")
_MARKER_NAMES = frozenset(
    {"group", "endgroup", "error", "warning", "notice", "command", "debug", "section", "add-mask"}
)
_EXIT_CODE = re.compile(
    r"(?i)\b(?:process completed with exit code|exited with code|exit code)\s*[:=]?\s*(\d{1,3})\b"
)

# Ordered so that the first matching pattern for a kind wins; kinds are
# deduplicated per line. Patterns are deliberately simple and bounded.
_SIGNAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("test_failure", re.compile(r"^\s*FAILED\b")),
    ("test_failure", re.compile(r"(?i)\bassertionerror\b")),
    ("test_failure", re.compile(r"^\s*---\s*FAIL:")),
    ("test_failure", re.compile(r"^FAIL\s+\S")),
    ("test_failure", re.compile(r"^\s*●\s")),
    ("test_failure", re.compile(r"^\s*✕\s")),
    ("test_failure", re.compile(r"(?i)\b\d+\s+failing\b")),
    ("lint_error", re.compile(r"^[^\s:][^:\n]{0,200}:\d+:\d+:\s+[A-Z]{1,2}\d{1,4}\b")),
    (
        "lint_error",
        re.compile(
            r"(?i)\b(?:ruff|flake8|pylint|eslint|stylelint|prettier|black|isort|mypy)\b"
            r"[^\n]{0,120}\b(?:error|errors|failed|failure|problem|problems)\b"
        ),
    ),
    ("lint_error", re.compile(r"(?i)^\s*\d+:\d+\s+error\s+")),
    ("build_error", re.compile(r"^npm ERR!")),
    ("build_error", re.compile(r"\berror TS\d{1,6}\b")),
    ("build_error", re.compile(r"\berror\[E\d{1,6}\]")),
    ("build_error", re.compile(r"(?i)\bfailed to solve\b")),
    ("build_error", re.compile(r"\bBUILD FAILED\b")),
    ("build_error", re.compile(r"(?i)\bcould not resolve dependencies\b")),
    ("build_error", re.compile(r"(?i)\bcompilation failed\b")),
    ("build_error", re.compile(r"^make(?:\[\d+\])?: \*\*\*")),
    ("build_error", re.compile(r"(?i)\berror:\s")),
    ("python_exception", re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception):")),
    ("python_exception", re.compile(r"^Traceback \(most recent call last\):")),
    ("stack_trace", re.compile(r'^\s+File ".*", line \d+')),
    ("stack_trace", re.compile(r"^\s+at\s+\S+")),
    ("dependency_error", re.compile(r"(?i)\bcould not find a version that satisfies\b")),
    ("dependency_error", re.compile(r"(?i)\bno matching distribution found\b")),
    ("dependency_error", re.compile(r"\bERR_PACKAGE_PATH_NOT_EXPORTED\b")),
    ("dependency_error", re.compile(r"(?i)\bunable to resolve dependency\b")),
    ("dependency_error", re.compile(r"(?i)\bnpm ERR! 404\b")),
    (
        "timeout",
        re.compile(r"(?i)\b(?:timed out|timeout exceeded|deadline exceeded|operation timed out)\b"),
    ),
    (
        "out_of_memory",
        re.compile(r"(?i)\b(?:out of memory|oomkilled|memoryerror|java\.lang\.OutOfMemoryError)\b"),
    ),
    ("out_of_memory", re.compile(r"(?i)\bheap out of memory\b")),
    (
        "network_error",
        re.compile(
            r"(?i)\b(?:ECONNREFUSED|ENOTFOUND|ETIMEDOUT|EAI_AGAIN|connection refused|"
            r"could not resolve host|temporary failure in name resolution|"
            r"network is unreachable|ssl certificate|tls handshake|connection reset by peer)\b"
        ),
    ),
    (
        "auth_error",
        re.compile(
            r"(?i)\b(?:401 Unauthorized|403 Forbidden|authentication failed|invalid token|"
            r"permission denied \(publickey\)|access denied|bad credentials)\b"
        ),
    ),
    ("auth_error", re.compile(r"(?i)\bunauthorized\b")),
    (
        "command_error",
        re.compile(
            r"(?i)\b(?:command not found|no such file or directory|"
            r"is not recognized as an internal or external command)\b"
        ),
    ),
    (
        "cancelled",
        re.compile(
            r"(?i)\b(?:the operation was canceled|the job was cancelled|"
            r"job cancelled|cancelled by user)\b"
        ),
    ),
    ("error_line", re.compile(r"(?i)^\s*(?:error|fatal|panic)\s*[:\-]")),
    ("error_line", re.compile(r"(?i)^\s*\[(?:ERROR|FATAL)\]")),
)


@dataclass(frozen=True)
class LogSignal:
    kind: str
    line_number: int
    excerpt: str
    section: str | None = None
    exit_code: int | None = None
    timestamp: datetime | None = None


@dataclass(frozen=True)
class ParsedLog:
    line_count: int
    truncated: bool
    signals_truncated: bool
    sections: tuple[str, ...]
    signals: tuple[LogSignal, ...]
    error_count: int
    warning_count: int
    exit_codes: tuple[int, ...]
    first_signal_line: int | None


def _parse_timestamp(value: str) -> datetime | None:
    body = value[:-1]  # drop trailing Z
    if "." in body:
        head, fraction = body.split(".", 1)
        body = f"{head}.{(fraction + '000000')[:6]}"
    try:
        parsed = datetime.fromisoformat(body)
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC)


def _normalise_line(
    raw: str, *, max_line_chars: int
) -> tuple[str, datetime | None, tuple[str, ...], bool]:
    """Return (text, timestamp, markers, line_was_truncated) for one raw line."""
    line = raw.rstrip("\r\n")
    timestamp: datetime | None = None
    match = _TIMESTAMP_PREFIX.match(line)
    if match is not None:
        parsed = _parse_timestamp(match.group("ts"))
        if parsed is not None:
            timestamp = parsed
            line = match.group("rest")

    truncated = False
    if len(line) > max_line_chars:
        line = line[:max_line_chars] + " [line truncated]"
        truncated = True

    markers: tuple[str, ...] = ()
    marker = _MARKER.match(line)
    if marker is not None and marker.group("name").lower() in _MARKER_NAMES:
        name = marker.group("name").lower()
        rest = marker.group("rest")
        markers = (name,)
        if name == "group":
            line = rest.strip()
        elif name == "endgroup":
            line = ""
        elif name == "add-mask":
            line = "[masked]"
        else:
            line = rest.lstrip()
    return line, timestamp, markers, truncated


def parse_log(
    text: str,
    *,
    max_lines: int = DEFAULT_MAX_LINES,
    max_line_chars: int = DEFAULT_MAX_LINE_CHARS,
    max_signals: int = DEFAULT_MAX_SIGNALS,
) -> ParsedLog:
    """Parse redacted log text into bounded sections and failure signals."""
    if max_lines < 1 or max_line_chars < 1 or max_signals < 1:
        raise ValueError("max_lines, max_line_chars and max_signals must be positive")

    if text.startswith("\ufeff"):
        text = text[1:]

    line_count = 0
    truncated = False
    signals_truncated = False
    signals: list[LogSignal] = []
    sections: list[str] = []
    seen_sections: set[str] = set()
    section_stack: list[str] = []
    error_count = 0
    warning_count = 0
    exit_codes: list[int] = []
    first_signal_line: int | None = None

    stream = io.StringIO(text)
    for raw in stream:
        if line_count >= max_lines:
            truncated = True
            break
        line_count += 1

        line, timestamp, markers, line_truncated = _normalise_line(
            raw, max_line_chars=max_line_chars
        )
        if line_truncated:
            truncated = True

        if "group" in markers:
            name = line[:MAX_SECTION_NAME_CHARS]
            if name:
                if len(section_stack) < MAX_SECTION_DEPTH:
                    section_stack.append(name)
                if name not in seen_sections and len(sections) < MAX_SECTIONS:
                    seen_sections.add(name)
                    sections.append(name)
        elif "endgroup" in markers and section_stack:
            section_stack.pop()
        section = section_stack[-1] if section_stack else None

        if "error" in markers:
            error_count += 1
        elif "warning" in markers:
            warning_count += 1

        if signals_truncated:
            continue

        kinds: list[str] = []
        if "error" in markers:
            kinds.append("error_marker")
        for kind, pattern in _SIGNAL_PATTERNS:
            if kind not in kinds and pattern.search(line):
                kinds.append(kind)

        exit_code: int | None = None
        exit_match = _EXIT_CODE.search(line)
        if exit_match is not None:
            code = int(exit_match.group(1))
            if code != 0:
                exit_code = code
                if code not in exit_codes:
                    exit_codes.append(code)
                if code == 137 and "out_of_memory" not in kinds:
                    kinds.append("out_of_memory")
                if "exit_code" not in kinds:
                    kinds.append("exit_code")

        if not kinds:
            continue

        if first_signal_line is None:
            first_signal_line = line_count
        excerpt = line.strip()[:MAX_EXCERPT_CHARS]
        for kind in kinds:
            if len(signals) >= max_signals:
                signals_truncated = True
                break
            signals.append(
                LogSignal(
                    kind=kind,
                    line_number=line_count,
                    excerpt=excerpt,
                    section=section,
                    exit_code=exit_code if kind in ("exit_code", "out_of_memory") else None,
                    timestamp=timestamp,
                )
            )

    return ParsedLog(
        line_count=line_count,
        truncated=truncated,
        signals_truncated=signals_truncated,
        sections=tuple(sections),
        signals=tuple(signals),
        error_count=error_count,
        warning_count=warning_count,
        exit_codes=tuple(exit_codes),
        first_signal_line=first_signal_line,
    )
