"""Redaction and terminal-safety for untrusted CI logs.

Two separate concerns, applied in this order:

1. **Terminal safety** - strip ANSI escape sequences and C0/DEL control bytes
   (except newline and tab), normalise carriage returns and remove Unicode
   bidi/zero-width format characters. A log line must never be able to move the
   cursor, clear the screen or visually reorder text.
2. **Secret redaction** - replace known credential shapes with
   ``[REDACTED:<kind>]``. This is deliberately pattern-based and therefore
   best-effort: it catches well-known token formats and assignments, not
   arbitrary secrets. The limitation is documented in the threat model.

Redaction runs **before** storage. Raw logs are never written to disk or the
database, and the redaction version is stored alongside each artifact so a
future improvement can identify older artifacts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

REDACTION_VERSION = "1"

# Bounded to avoid pathological backtracking on multi-megabyte lines.
_ANSI_ESCAPE = re.compile(
    r"""
    \x1b
    (?:
        [@-Z\\-_]                      # single-character escapes
      | \[ [0-?]{0,32} [ -/]{0,8} [@-~]  # CSI ... final byte
      | \] [^\x07\x1b]{0,4096} (?:\x07|\x1b\\)  # OSC ... BEL or ST
    )
    """,
    re.VERBOSE,
)

_CONTROL_BYTES = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_BIDI_AND_ZERO_WIDTH = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\u2028\u2029]")

_PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----"
    r".{0,20000}?"
    r"-----END [A-Z0-9 ]{0,40}PRIVATE KEY-----",
    re.DOTALL,
)
_PRIVATE_KEY_HEADER = re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY-----")

# Specific token shapes. Quantifiers are bounded; none can backtrack
# catastrophically because every repetition is followed by a distinct literal
# or a fixed character class.
_TOKEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,255}\b")),
    ("github_token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,255}\b")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,250}\b")),
    ("stripe_key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,255}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("npm_token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    ("pypi_token", re.compile(r"\bpypi-[A-Za-z0-9_-]{50,255}\b")),
    (
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    ),
)

_AUTHORIZATION = re.compile(
    r"(?i)\bauthorization\s*[:=]\s*"
    r"(?:(?:bearer|token|basic)\s+)?"
    r"[A-Za-z0-9._~+/=-]{8,}"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{20,}")
_ASSIGNMENT = re.compile(
    r"(?i)\b([A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|TOKEN|API[_-]?KEY|"
    r"ACCESS[_-]?KEY|PRIVATE[_-]?KEY|CLIENT[_-]?SECRET)[A-Z0-9_]*)"
    r"\s*[:=]\s*[\"']?(?!\[REDACTED)([^\s\"',;]{4,})[\"']?"
)
_URL_CREDENTIALS = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@")
_DOCKER_AUTH = re.compile(r'(?i)"auth"\s*:\s*"[A-Za-z0-9+/=]{8,}"')


@dataclass(frozen=True)
class RedactionResult:
    text: str
    redactions: int
    version: str = REDACTION_VERSION
    truncated: bool = False


def strip_control_sequences(text: str) -> str:
    """Remove terminal control sequences and unsafe Unicode formatting."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _ANSI_ESCAPE.sub("", text)
    text = _CONTROL_BYTES.sub("", text)
    return _BIDI_AND_ZERO_WIDTH.sub("", text)


def redact_secrets(text: str) -> tuple[str, int]:
    """Replace recognised credential shapes; return text and replacement count."""
    count = 0

    def replace_block(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return "[REDACTED:private_key]"

    text = _PRIVATE_KEY_BLOCK.sub(replace_block, text)
    text = _PRIVATE_KEY_HEADER.sub(replace_block, text)

    for kind, pattern in _TOKEN_PATTERNS:

        def replace_token(match: re.Match[str], kind: str = kind) -> str:
            nonlocal count
            count += 1
            return f"[REDACTED:{kind}]"

        text = pattern.sub(replace_token, text)

    def replace_authorization(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return "authorization: [REDACTED:authorization]"

    text = _AUTHORIZATION.sub(replace_authorization, text)

    def replace_bearer(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return "Bearer [REDACTED:bearer]"

    text = _BEARER.sub(replace_bearer, text)

    def replace_assignment(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{match.group(1)}=[REDACTED:assignment]"

    text = _ASSIGNMENT.sub(replace_assignment, text)

    def replace_url(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"{match.group(1)}[REDACTED:url_credentials]@"

    text = _URL_CREDENTIALS.sub(replace_url, text)

    def replace_docker_auth(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return '"auth": "[REDACTED:docker_auth]"'

    text = _DOCKER_AUTH.sub(replace_docker_auth, text)
    return text, count


def sanitize_log(text: str, *, max_lines: int | None = None) -> RedactionResult:
    """Make an untrusted log safe to store and render.

    ``max_lines`` truncates the retained text (the caller sets
    ``is_truncated`` from the result) so a single job cannot create an
    unbounded number of lines even when its byte size is within the limit.
    """
    text = strip_control_sequences(text)
    text, redactions = redact_secrets(text)
    truncated = False
    if max_lines is not None and text.count("\n") + 1 > max_lines:
        lines = text.splitlines(keepends=True)
        text = "".join(lines[:max_lines])
        if text and not text.endswith("\n"):
            text += "\n"
        text += "[TRUNCATED: line limit reached]\n"
        truncated = True
    return RedactionResult(text=text, redactions=redactions, truncated=truncated)
