"""Unit tests for structured logging, redaction and request correlation."""

from __future__ import annotations

import json
import logging

from app.core.logging import (
    JsonFormatter,
    RedactingTextFormatter,
    RequestIdFilter,
    log_event,
    redact_log_text,
    sanitize_log_fields,
    sanitize_log_value,
)
from app.core.request_context import (
    bind_request_id,
    get_request_id,
    new_request_id,
    normalise_request_id,
)


def _record(message: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=message,
        args=(),
        exc_info=None,
    )
    record.request_id = "req-123"
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_json_formatter_includes_request_id_and_structured_fields() -> None:
    record = _record(
        "HTTP request completed",
        event="http.request.completed",
        method="GET",
        route="/api/v1/repositories/{repository_id}",
        status=200,
        duration_ms=12.5,
    )

    payload = json.loads(JsonFormatter().format(record))

    assert payload["request_id"] == "req-123"
    assert payload["event"] == "http.request.completed"
    assert payload["method"] == "GET"
    assert payload["route"] == "/api/v1/repositories/{repository_id}"
    assert payload["status"] == 200
    assert payload["duration_ms"] == 12.5


def test_json_formatter_drops_unsafe_field_names_and_redacts_sensitive_keys() -> None:
    record = _record(
        "Event",
        event="test.event",
        password="hunter2",
        oauth_token="should-not-appear",
        **{"bad-name": "dropped", "UPPER": "dropped"},
    )

    text = JsonFormatter().format(record)
    payload = json.loads(text)

    assert payload["password"] == "[REDACTED]"
    assert payload["oauth_token"] == "[REDACTED]"
    assert "hunter2" not in text
    assert "should-not-appear" not in text
    assert "bad-name" not in payload
    assert "UPPER" not in payload


def test_json_formatter_redacts_secret_shapes_in_values_messages_and_exceptions() -> None:
    github_token = "ghp_" + "A" * 36
    record = _record(
        f"Failed with token {github_token}",
        event="failure",
        note=f"bearer={github_token}",
    )
    try:
        raise RuntimeError(f"boom url=postgresql://user:supersecret@db/app {github_token}")
    except RuntimeError:
        import sys

        record.exc_info = sys.exc_info()

    text = JsonFormatter().format(record)
    payload = json.loads(text)

    assert github_token not in text
    assert "supersecret" not in text
    assert "[REDACTED:github_token]" in payload["message"]
    assert payload["note"] == "bearer=[REDACTED:github_token]"
    assert "[REDACTED:url_credentials]" in payload["exception"]


def test_log_values_are_single_line_and_bounded() -> None:
    record = _record(
        "Event",
        event="test.event",
        note="line1\nline2\r\nline3\x00end " + "x" * 700,
    )

    payload = json.loads(JsonFormatter().format(record))

    assert "\n" not in payload["note"]
    assert "\x00" not in payload["note"]
    assert len(payload["note"]) == 512
    assert payload["note"].endswith("...")


def test_text_formatter_redacts_secret_shapes() -> None:
    token = "ghp_" + "B" * 36
    record = _record(f"Login with {token}")
    with bind_request_id("req-123"):
        RequestIdFilter().filter(record)
    formatter = RedactingTextFormatter("%(levelname)s [%(request_id)s] %(name)s | %(message)s")

    output = formatter.format(record)

    assert token not in output
    assert "[REDACTED:github_token]" in output
    assert "[req-123]" in output


def test_sanitize_helpers_bound_and_redact_values() -> None:
    assert sanitize_log_value(None) is None
    assert sanitize_log_value(True) is True
    assert sanitize_log_value(7) == 7
    assert sanitize_log_value(float("inf")) == "inf"
    assert sanitize_log_value("a\nb") == "a b"
    assert redact_log_text("token=ghp_" + "C" * 36) == ("token=[REDACTED:github_token]")
    cleaned = sanitize_log_fields({"api_key": "abc", "good": "value", "Bad": "x"})
    assert cleaned == {"api_key": "[REDACTED]", "good": "value"}


def test_nested_log_values_are_recursively_redacted_and_bounded() -> None:
    nested = sanitize_log_value(
        {
            "token": "plain-secret",
            "safe": {"password": "hidden", "note": "line\nbreak"},
            "items": [{"secret": "x"}, "ok"] * 15,
            "BadKey": "dropped",
        }
    )

    assert nested["token"] == "[REDACTED]"
    assert nested["safe"] == {"password": "[REDACTED]", "note": "line break"}
    assert "BadKey" not in nested
    assert len(nested["items"]) == 21
    assert nested["items"][-1] == "[TRUNCATED]"
    assert nested["items"][0] == {"secret": "[REDACTED]"}
    assert sanitize_log_value({"a": {"b": {"c": {"d": "too deep"}}}}) == {
        "a": {"b": {"c": {"d": "[TRUNCATED]"}}}
    }


def test_log_event_attaches_event_and_fields(caplog) -> None:
    logger = logging.getLogger("app.test.events")
    with caplog.at_level(logging.INFO, logger="app.test.events"):
        log_event(logger, logging.INFO, "test.event", count=2, outcome="ok")

    record = caplog.records[-1]
    assert record.getMessage() == "test.event"
    assert record.event == "test.event"  # type: ignore[attr-defined]
    assert record.count == 2  # type: ignore[attr-defined]
    assert record.outcome == "ok"  # type: ignore[attr-defined]


def test_request_id_helpers_validate_and_bind_context() -> None:
    generated = new_request_id()
    assert len(generated) == 32
    assert normalise_request_id("req-abc_123.4") == "req-abc_123.4"
    assert normalise_request_id("bad id\ninjected") is None
    assert normalise_request_id("x" * 65) is None
    assert normalise_request_id(None) is None

    assert get_request_id() is None
    with bind_request_id("req-correlated") as bound:
        assert bound == "req-correlated"
        assert get_request_id() == "req-correlated"
    assert get_request_id() is None

    with bind_request_id("bad id\n") as fallback:
        assert len(fallback) == 32
