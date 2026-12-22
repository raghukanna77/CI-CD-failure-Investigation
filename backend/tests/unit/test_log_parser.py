"""Unit tests for deterministic CI log parsing and signal extraction."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.parsing.logs import parse_log


def _kinds(text: str) -> set[str]:
    return {signal.kind for signal in parse_log(text).signals}


def test_timestamp_markers_and_sections_are_normalised() -> None:
    text = (
        "\ufeff2026-01-01T10:00:00.1234567Z ##[group]Build\n"
        "2026-01-01T10:00:01.0000000Z compiling\n"
        "2026-01-01T10:00:02.0000000Z ##[warning]deprecated option\n"
        "2026-01-01T10:00:03.0000000Z ##[error]Process completed with exit code 2.\n"
        "2026-01-01T10:00:04.0000000Z ##[endgroup]\n"
        "2026-01-01T10:00:05.0000000Z plain line\n"
    )

    parsed = parse_log(text)

    assert parsed.line_count == 6
    assert parsed.sections == ("Build",)
    assert parsed.error_count == 1
    assert parsed.warning_count == 1
    assert parsed.exit_codes == (2,)
    assert parsed.first_signal_line == 4
    assert [signal.kind for signal in parsed.signals] == ["error_marker", "exit_code"]
    for signal in parsed.signals:
        assert signal.line_number == 4
        assert signal.section == "Build"
        assert signal.timestamp == datetime(2026, 1, 1, 10, 0, 3, tzinfo=UTC)
        assert signal.excerpt == "Process completed with exit code 2."
        assert "##[error]" not in signal.excerpt


def test_nested_sections_restore_parent() -> None:
    text = (
        "##[group]Outer\n"
        "##[group]Inner\n"
        "##[error]inner failed\n"
        "##[endgroup]\n"
        "##[error]outer failed\n"
        "##[endgroup]\n"
    )

    parsed = parse_log(text)

    assert parsed.sections == ("Outer", "Inner")
    errors = [signal for signal in parsed.signals if signal.kind == "error_marker"]
    assert [(signal.section, signal.line_number) for signal in errors] == [
        ("Inner", 3),
        ("Outer", 5),
    ]


def test_pytest_failure_fixture() -> None:
    text = (
        "2026-01-01T10:00:00.0000000Z ##[group]Run pytest\n"
        "2026-01-01T10:00:01.0000000Z FAILED tests/test_api.py::test_health - AssertionError\n"
        "2026-01-01T10:00:01.0000000Z E   AssertionError: assert 500 == 200\n"
        "2026-01-01T10:00:02.0000000Z ##[error]Process completed with exit code 1.\n"
        "2026-01-01T10:00:02.0000000Z ##[endgroup]\n"
    )

    parsed = parse_log(text)

    assert "test_failure" in _kinds(text)
    kinds = [signal.kind for signal in parsed.signals]
    assert kinds.count("test_failure") == 2
    assert "error_marker" in kinds
    assert "exit_code" in kinds
    exit_signal = next(signal for signal in parsed.signals if signal.kind == "exit_code")
    assert exit_signal.exit_code == 1
    assert exit_signal.section == "Run pytest"
    assert parsed.exit_codes == (1,)


def test_traceback_and_stack_frames() -> None:
    text = (
        "Traceback (most recent call last):\n"
        '  File "/app/main.py", line 12, in handler\n'
        "    return compute()\n"
        "ValueError: invalid value\n"
        "    at Object.<anonymous> (/app/index.js:10:5)\n"
    )

    parsed = parse_log(text)
    kinds = [signal.kind for signal in parsed.signals]

    assert kinds.count("python_exception") == 2
    assert kinds.count("stack_trace") == 2
    assert parsed.signals[0].line_number == 1


@pytest.mark.parametrize(
    ("line", "expected_kind"),
    [
        ("npm ERR! code ERESOLVE", "build_error"),
        ("src/app.ts(10,5): error TS2322: Type 'string' is not assignable", "build_error"),
        ("error[E0425]: cannot find value `x`", "build_error"),
        ("ERROR: failed to solve: process did not complete successfully", "build_error"),
        ("BUILD FAILED in 3s", "build_error"),
        ("Could not find a version that satisfies the requirement foo", "dependency_error"),
        ("No matching distribution found for foo", "dependency_error"),
        ("npm ERR! 404 Not Found", "dependency_error"),
        ("The operation timed out after 300 seconds", "timeout"),
        ("FATAL ERROR: Reached heap out of memory", "out_of_memory"),
        ("JavaScript heap out of memory", "out_of_memory"),
        ("connect ECONNREFUSED 127.0.0.1:5432", "network_error"),
        ("Could not resolve host: registry.example", "network_error"),
        ("fatal: Authentication failed for 'https://github.com/acme/repo'", "auth_error"),
        ("403 Forbidden", "auth_error"),
        ("bash: pytest: command not found", "command_error"),
        ("The operation was canceled.", "cancelled"),
        ("ERROR: something went wrong", "error_line"),
        ("[FATAL] cannot continue", "error_line"),
        ("make: *** [Makefile:10: build] Error 2", "build_error"),
        ("app/main.py:10:5: E501 Line too long", "lint_error"),
        ("ruff check failed with 2 errors", "lint_error"),
        ("  12:3  error  Unexpected var  no-unused-vars", "lint_error"),
    ],
)
def test_failure_signal_patterns(line: str, expected_kind: str) -> None:
    parsed = parse_log(line)

    assert expected_kind in {signal.kind for signal in parsed.signals}
    assert parsed.signals[0].line_number == 1


def test_exit_code_137_implies_out_of_memory() -> None:
    parsed = parse_log("Process completed with exit code 137.\n")

    kinds = [signal.kind for signal in parsed.signals]
    assert "exit_code" in kinds
    assert "out_of_memory" in kinds
    assert parsed.exit_codes == (137,)
    assert all(signal.exit_code == 137 for signal in parsed.signals)


def test_zero_exit_code_is_not_a_signal() -> None:
    parsed = parse_log("Process completed with exit code 0.\n")

    assert parsed.signals == ()
    assert parsed.exit_codes == ()
    assert parsed.first_signal_line is None


def test_add_mask_marker_payload_is_not_parsed_as_content() -> None:
    parsed = parse_log("##[add-mask]FAILED super-secret-value\n")

    assert parsed.signals == ()
    assert parsed.sections == ()


def test_line_limit_truncates_and_stops_early() -> None:
    text = "FAILED one\nFAILED two\nFAILED three\n"

    parsed = parse_log(text, max_lines=2)

    assert parsed.line_count == 2
    assert parsed.truncated is True
    assert [signal.line_number for signal in parsed.signals] == [1, 2]


def test_long_line_is_truncated_and_excerpt_bounded() -> None:
    parsed = parse_log("FAILED " + "x" * 2000 + "\n", max_line_chars=100)

    assert parsed.truncated is True
    assert len(parsed.signals) == 1
    assert len(parsed.signals[0].excerpt) <= 300
    assert "[line truncated]" in parsed.signals[0].excerpt


def test_signal_cap_sets_flag_and_keeps_scanning_counts() -> None:
    text = "".join(f"FAILED test_{i}\n" for i in range(10)) + "##[error]last\n"

    parsed = parse_log(text, max_signals=2)

    assert len(parsed.signals) == 2
    assert parsed.signals_truncated is True
    assert parsed.line_count == 11
    assert parsed.error_count == 1


def test_empty_and_benign_logs_have_no_signals() -> None:
    assert parse_log("").signals == ()
    assert parse_log("").line_count == 0

    benign = parse_log(
        "2026-01-01T10:00:00Z tests/test_api.py::test_health PASSED\ncoverage: 91%\n"
    )
    assert benign.signals == ()
    assert benign.line_count == 2
    assert benign.truncated is False


def test_invalid_bounds_are_rejected() -> None:
    with pytest.raises(ValueError):
        parse_log("x", max_lines=0)
    with pytest.raises(ValueError):
        parse_log("x", max_line_chars=0)
    with pytest.raises(ValueError):
        parse_log("x", max_signals=0)
