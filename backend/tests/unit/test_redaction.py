"""Redaction and terminal-safety tests using realistic secret shapes."""

from __future__ import annotations

from app.security.redaction import (
    REDACTION_VERSION,
    redact_secrets,
    sanitize_log,
    strip_control_sequences,
)

SECRETS = {
    "github_classic": "ghp_" + "a" * 36,
    "github_fine_grained": "github_pat_" + "b" * 30,
    "github_installation": "ghs_" + "c" * 36,
    "aws": "AKIA" + "D" * 16,
    "slack": "xoxb-" + "1" * 12,
    "stripe": "sk_live_" + "e" * 24,
    "google": "AIza" + "f" * 35,
    "npm": "npm_" + "g" * 36,
    "pypi": "pypi-" + "h" * 60,
    "jwt": "eyJ" + "i" * 12 + "." + "j" * 12 + "." + "k" * 12,
}


def test_known_token_shapes_are_redacted() -> None:
    text = "\n".join(f"value {value}" for value in SECRETS.values())

    redacted, count = redact_secrets(text)

    assert count >= len(SECRETS)
    for name, value in SECRETS.items():
        assert value not in redacted, name
    assert "[REDACTED:github_token]" in redacted
    assert "[REDACTED:aws_access_key]" in redacted
    assert "[REDACTED:jwt]" in redacted


def test_private_key_block_is_removed_entirely() -> None:
    text = (
        "before\n"
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIEowIBAAKCAQEA\n"
        "-----END RSA PRIVATE KEY-----\n"
        "after\n"
    )

    redacted, count = redact_secrets(text)

    assert count == 1
    assert "MIIEowIBAAKCAQEA" not in redacted
    assert redacted == "before\n[REDACTED:private_key]\nafter\n"


def test_assignments_and_authorization_headers_are_redacted() -> None:
    text = (
        "export DATABASE_PASSWORD=supersecret\n"
        "API_KEY='abcdef123456'\n"
        "Authorization: Bearer abcdefghijklmnop\n"
        "curl -H 'authorization: token abcdefghijklmnop'\n"
        "postgres://user:letmein@db.internal/app\n"
        '{"auth": "dXNlcjpwYXNzd29yZA=="}\n'
    )

    redacted, _ = redact_secrets(text)

    assert "supersecret" not in redacted
    assert "abcdef123456" not in redacted
    assert "abcdefghijklmnop" not in redacted
    assert "letmein" not in redacted
    assert "dXNlcjpwYXNzd29yZA==" not in redacted
    assert "DATABASE_PASSWORD=[REDACTED:assignment]" in redacted


def test_redaction_is_idempotent_for_placeholders() -> None:
    once, _ = redact_secrets("TOKEN=ghp_" + "a" * 36)
    twice, count = redact_secrets(once)

    assert twice == once
    assert count == 0


def test_ansi_and_control_sequences_are_removed() -> None:
    text = (
        "\x1b[2J\x1b[31mred\x1b[0m\n"
        "\x1b]8;;https://evil.example\x07link\x1b]8;;\x07\n"
        "carriage\rreturn\x00null\x08backspace\x7fdelete\n"
        "bidi\u202eevil\u202c and zero\u200bwidth\n"
    )

    cleaned = strip_control_sequences(text)

    assert "\x1b" not in cleaned
    assert "\x00" not in cleaned
    assert "\x08" not in cleaned
    assert "\x7f" not in cleaned
    assert "\r" not in cleaned
    assert "\u202e" not in cleaned
    assert "\u200b" not in cleaned
    assert cleaned.startswith("red\n")
    assert "carriage\nreturn" in cleaned


def test_sanitize_log_strips_then_redacts_and_versions_result() -> None:
    result = sanitize_log("\x1b[31mTOKEN=ghp_" + "a" * 36 + "\x1b[0m\n")

    assert result.version == REDACTION_VERSION
    assert result.redactions >= 1
    assert "\x1b" not in result.text
    assert "ghp_" not in result.text
    assert result.text == "TOKEN=[REDACTED:github_token]\n"


def test_line_limit_truncates_and_marks_output() -> None:
    result = sanitize_log("one\ntwo\nthree\nfour\n", max_lines=2)

    assert result.text == "one\ntwo\n[TRUNCATED: line limit reached]\n"
    assert result.truncated is True


def test_benign_text_is_unchanged() -> None:
    text = "tests/test_api.py::test_health PASSED\ncoverage: 91%\n"

    result = sanitize_log(text)

    assert result.text == text
    assert result.redactions == 0
