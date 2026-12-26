"""Unit tests for the dependency-free Prometheus metrics registry."""

from __future__ import annotations

import pytest

from app.core.metrics import (
    HISTOGRAM_BUCKETS,
    METRIC_HTTP_DURATION,
    METRIC_HTTP_REQUESTS,
    METRICS,
    MetricsRegistry,
    normalise_http_method,
    normalise_http_route,
    normalise_status_code,
    normalise_webhook_event,
    observe_http_request,
    record_investigation_outcome,
    record_logs_purged,
    record_rate_limit_rejection,
    record_readiness_check,
    record_webhook_event,
)


def test_counter_gauge_and_histogram_render_in_prometheus_format() -> None:
    registry = MetricsRegistry()
    registry.inc_counter("cifi_example_total", {"b": "two", "a": "one"})
    registry.inc_counter("cifi_example_total", {"b": "two", "a": "one"}, amount=2)
    registry.inc_gauge("cifi_example_gauge", {}, amount=3)
    registry.observe_histogram("cifi_example_seconds", {"route": "/x"}, 0.02)

    output = registry.render()

    assert "# TYPE cifi_example_total counter" in output
    assert 'cifi_example_total{a="one",b="two"} 3' in output
    assert "# TYPE cifi_example_gauge gauge" in output
    assert "cifi_example_gauge 3" in output
    assert "# TYPE cifi_example_seconds histogram" in output
    assert 'cifi_example_seconds_bucket{le="0.005",route="/x"} 0' in output
    assert 'cifi_example_seconds_bucket{le="0.025",route="/x"} 1' in output
    assert 'cifi_example_seconds_bucket{le="+Inf",route="/x"} 1' in output
    assert 'cifi_example_seconds_sum{route="/x"} 0.02' in output
    assert 'cifi_example_seconds_count{route="/x"} 1' in output
    assert len(HISTOGRAM_BUCKETS) == 12


def test_histogram_buckets_are_cumulative_and_values_are_bounded() -> None:
    registry = MetricsRegistry()
    registry.observe_histogram("cifi_h", {}, 0.5)
    registry.observe_histogram("cifi_h", {}, 100.0)
    registry.observe_histogram("cifi_h", {}, -5.0)

    output = registry.render()

    # Negative observations are clamped to 0 so they land in the first bucket.
    assert 'cifi_h_bucket{le="0.5"} 2' in output
    assert 'cifi_h_bucket{le="30"} 2' in output
    assert 'cifi_h_bucket{le="+Inf"} 3' in output
    assert "cifi_h_count 3" in output
    assert "cifi_h_sum 100.5" in output


def test_labels_are_escaped_and_control_characters_removed() -> None:
    registry = MetricsRegistry()
    registry.inc_counter("cifi_labels_total", {"note": 'line\n"quoted"\\slash'})
    registry.inc_counter("cifi_labels_total", {"note": "ok\x00value"})

    output = registry.render()

    assert 'note="line \\"quoted\\"\\\\slash"' in output
    assert 'note="ok value"' in output
    assert "\x00" not in output


def test_long_and_invalid_label_names_are_bounded_or_dropped() -> None:
    registry = MetricsRegistry()
    registry.inc_counter(
        "cifi_bad_labels_total",
        {"UPPER": "x", "bad-name": "y", "long": "z" * 500, "good": "v"},
    )

    output = registry.render()

    assert "UPPER" not in output
    assert "bad-name" not in output
    assert 'good="v"' in output
    assert "z" * 129 not in output


def test_series_cardinality_is_capped_with_other_fallback() -> None:
    registry = MetricsRegistry(max_series_per_metric=2)
    registry.inc_counter("cifi_capped_total", {"route": "/a"})
    registry.inc_counter("cifi_capped_total", {"route": "/b"})
    registry.inc_counter("cifi_capped_total", {"route": "/c"})
    registry.inc_counter("cifi_capped_total", {"route": "/d"})

    output = registry.render()

    assert 'route="/a"' in output
    assert 'route="/b"' in output
    assert 'route="/c"' not in output
    assert 'route="/d"' not in output
    assert 'route="other"} 2' in output
    assert len([line for line in output.splitlines() if line.startswith("cifi_capped")]) == 3


def test_label_normalisation_bounds_untrusted_values() -> None:
    assert normalise_http_method("get") == "GET"
    assert normalise_http_method("TRACE-FAKE") == "OTHER"
    assert normalise_http_route("/api/v1/repositories/{repository_id}") == (
        "/api/v1/repositories/{repository_id}"
    )
    assert normalise_http_route("/api/v1/../../secret?token=1") == "unmatched"
    assert normalise_http_route(None) == "unmatched"
    assert normalise_status_code(204) == "204"
    assert normalise_status_code("999") == "500"
    assert normalise_webhook_event("workflow_run") == "workflow_run"
    assert normalise_webhook_event("evil_event") == "other"


def test_convenience_helpers_record_bounded_series() -> None:
    METRICS.reset()
    try:
        observe_http_request(
            method="get",
            route="/api/v1/repositories/{repository_id}",
            status=503,
            duration_seconds=0.123,
        )
        record_rate_limit_rejection("auth")
        record_rate_limit_rejection("unbounded-bucket")
        record_webhook_event("workflow_run", "processed")
        record_webhook_event("not-real", "not-real")
        record_readiness_check("database", "unavailable")
        record_investigation_outcome("worker", "completed")
        record_investigation_outcome("inline", "unknown-outcome")
        record_logs_purged(4)
        record_logs_purged(0)

        output = METRICS.render()

        assert (
            f'{METRIC_HTTP_REQUESTS}{{method="GET",'
            'route="/api/v1/repositories/{repository_id}",status="503"} 1'
        ) in output
        assert (
            f'{METRIC_HTTP_DURATION}_count{{method="GET",'
            'route="/api/v1/repositories/{repository_id}"} 1'
        ) in output
        assert 'cifi_rate_limit_rejections_total{bucket="auth"} 1' in output
        assert 'cifi_rate_limit_rejections_total{bucket="other"} 1' in output
        assert 'cifi_webhook_events_total{event="workflow_run",outcome="processed"} 1' in output
        assert 'cifi_webhook_events_total{event="other",outcome="other"} 1' in output
        assert 'cifi_readiness_checks_total{check="database",result="unavailable"} 1' in output
        assert 'cifi_investigation_outcomes_total{mode="worker",outcome="completed"} 1' in output
        assert 'cifi_investigation_outcomes_total{mode="inline",outcome="other"} 1' in output
        assert "cifi_logs_purged_total 4" in output
    finally:
        METRICS.reset()


@pytest.mark.parametrize("amount", [-1, float("nan"), float("inf")])
def test_invalid_counter_amounts_are_ignored(amount: float) -> None:
    registry = MetricsRegistry()
    registry.inc_counter("cifi_amount_total", {}, amount=amount)
    assert registry.render() == ""
