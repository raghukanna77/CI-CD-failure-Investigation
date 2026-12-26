"""Dependency-free process metrics with a Prometheus text exposition.

Design notes
------------
* The project already has a deliberately small dependency footprint. A bounded
  counter/gauge/histogram registry is ~200 lines of standard-library code,
  avoids a native/client dependency and keeps tests deterministic. If richer
  features (exemplars, pushgateway, multiprocess aggregation) become necessary,
  swapping this module for ``prometheus_client`` is straightforward because
  callers use the helper functions below rather than its types.
* Metrics are per process and reset on restart, like any Prometheus client
  library. API instances expose ``GET /metrics``; Celery workers do not run an
  HTTP server yet and emit correlated structured task logs instead (documented
  in the architecture docs) so they can be correlated/scraped via log export.
* Cardinality is bounded on purpose: HTTP routes use registered route
  templates (never raw paths), methods are normalised to a small set, webhook/
  investigation/readiness labels are mapped to fixed enums, and every metric
  caps the number of distinct label sets. User ids, tenant ids, IP addresses,
  tokens, log snippets and raw URLs are never label values.
"""

from __future__ import annotations

import math
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

METRIC_HTTP_REQUESTS = "cifi_http_requests_total"
METRIC_HTTP_DURATION = "cifi_http_request_duration_seconds"
METRIC_HTTP_IN_FLIGHT = "cifi_http_requests_in_flight"
METRIC_RATE_LIMIT_REJECTIONS = "cifi_rate_limit_rejections_total"
METRIC_RATE_LIMIT_BACKEND_ERRORS = "cifi_rate_limit_backend_errors_total"
METRIC_WEBHOOK_EVENTS = "cifi_webhook_events_total"
METRIC_READINESS_CHECKS = "cifi_readiness_checks_total"
METRIC_INVESTIGATION_OUTCOMES = "cifi_investigation_outcomes_total"
METRIC_LOGS_PURGED = "cifi_logs_purged_total"

METRIC_HELP: dict[str, str] = {
    METRIC_HTTP_REQUESTS: "Total HTTP requests by method, route template and status code.",
    METRIC_HTTP_DURATION: "HTTP request duration in seconds by method and route template.",
    METRIC_HTTP_IN_FLIGHT: "HTTP requests currently being handled in this process.",
    METRIC_RATE_LIMIT_REJECTIONS: "Requests rejected by the rate limiter, by bucket.",
    METRIC_RATE_LIMIT_BACKEND_ERRORS: "Rate limiter backend errors, by component.",
    METRIC_WEBHOOK_EVENTS: "Processed GitHub webhook deliveries, by normalised event and outcome.",
    METRIC_READINESS_CHECKS: "Readiness probe outcomes, by check and result.",
    METRIC_INVESTIGATION_OUTCOMES: "Investigation outcomes, by execution mode and outcome.",
    METRIC_LOGS_PURGED: "Expired stored log artifacts deleted.",
}

HISTOGRAM_BUCKETS: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
    30.0,
)

_HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
_RATE_LIMIT_BUCKETS = frozenset({"auth", "webhook", "mutation", "read"})
_RATE_LIMIT_COMPONENTS = frozenset({"redis", "middleware"})
_WEBHOOK_EVENTS = frozenset(
    {
        "ping",
        "installation",
        "installation_repositories",
        "workflow_run",
        "workflow_job",
    }
)
_WEBHOOK_OUTCOMES = frozenset({"processed", "ignored", "duplicate", "failed", "error"})
_READINESS_CHECKS = frozenset({"database"})
_READINESS_RESULTS = frozenset({"ok", "unavailable"})
_INVESTIGATION_MODES = frozenset({"inline", "worker"})
_INVESTIGATION_OUTCOMES = frozenset(
    {"completed", "existing", "missing", "skipped_running", "not_queued", "failed"}
)

_LABEL_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,31}$")
_ROUTE_ALLOWED = re.compile(r"^[A-Za-z0-9_./{}:-]{1,200}$")
_STATUS_PATTERN = re.compile(r"^[1-5][0-9]{2}$")
CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")

MAX_LABEL_VALUE = 128
MAX_SERIES_PER_METRIC = 1000

LabelTuple = tuple[tuple[str, str], ...]


def _normalise_value(value: Any) -> str:
    text = "" if value is None else str(value)
    text = CONTROL_CHARACTERS.sub(" ", text)
    if len(text) > MAX_LABEL_VALUE:
        text = text[:MAX_LABEL_VALUE]
    return text or "other"


def _enum_label(value: Any, allowed: frozenset[str]) -> str:
    candidate = _normalise_value(value).lower()
    return candidate if candidate in allowed else "other"


def normalise_http_method(method: str) -> str:
    upper = (method or "").upper()
    return upper if upper in _HTTP_METHODS else "OTHER"


def normalise_http_route(route: str | None) -> str:
    if not route or not _ROUTE_ALLOWED.fullmatch(route):
        return "unmatched"
    return route


def normalise_status_code(status: int | str | None) -> str:
    text = str(status) if status is not None else "500"
    return text if _STATUS_PATTERN.fullmatch(text) else "500"


def normalise_webhook_event(event_type: str | None) -> str:
    candidate = (event_type or "").strip().lower()
    return candidate if candidate in _WEBHOOK_EVENTS else "other"


@dataclass
class _HistogramState:
    counts: list[int] = field(default_factory=lambda: [0] * len(HISTOGRAM_BUCKETS))
    total: float = 0.0
    count: int = 0

    def observe(self, value: float) -> None:
        for index, bound in enumerate(HISTOGRAM_BUCKETS):
            if value <= bound:
                self.counts[index] += 1
        self.total += value
        self.count += 1


def _escape_label_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _format_number(value: float) -> str:
    if not math.isfinite(value):
        return "0"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _format_bucket_bound(bound: float) -> str:
    if bound == float("inf"):
        return "+Inf"
    return _format_number(bound)


def _render_labels(labels: LabelTuple) -> str:
    if not labels:
        return ""
    inner = ",".join(f'{name}="{_escape_label_value(value)}"' for name, value in labels)
    return "{" + inner + "}"


def _render_labels_with_le(labels: LabelTuple, bound: float) -> str:
    items = list(labels)
    items.append(("le", _format_bucket_bound(bound)))
    items.sort(key=lambda item: item[0])
    inner = ",".join(f'{name}="{_escape_label_value(value)}"' for name, value in items)
    return "{" + inner + "}"


class MetricsRegistry:
    """Thread-safe, bounded Prometheus-style registry."""

    def __init__(self, *, max_series_per_metric: int = MAX_SERIES_PER_METRIC) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[LabelTuple, float]] = {}
        self._gauges: dict[str, dict[LabelTuple, float]] = {}
        self._histograms: dict[str, dict[LabelTuple, _HistogramState]] = {}
        self._max_series_per_metric = max_series_per_metric

    def _normalise_labels(self, labels: Mapping[str, Any]) -> LabelTuple:
        normalised: list[tuple[str, str]] = []
        for name in sorted(labels):
            if not isinstance(name, str) or not _LABEL_NAME.fullmatch(name):
                continue
            normalised.append((name, _normalise_value(labels[name])))
        return tuple(normalised)

    def _bounded_key(self, existing: Mapping[LabelTuple, Any], key: LabelTuple) -> LabelTuple:
        if key in existing or len(existing) < self._max_series_per_metric:
            return key
        fallback: LabelTuple = tuple((name, "other") for name, _value in key)
        return fallback

    def inc_counter(
        self, name: str, labels: Mapping[str, Any] | None = None, *, amount: float = 1.0
    ) -> None:
        if not math.isfinite(amount) or amount < 0:
            return
        key = self._normalise_labels(labels or {})
        with self._lock:
            series = self._counters.setdefault(name, {})
            key = self._bounded_key(series, key)
            series[key] = series.get(key, 0.0) + amount

    def inc_gauge(
        self, name: str, labels: Mapping[str, Any] | None = None, *, amount: float = 1.0
    ) -> None:
        if not math.isfinite(amount):
            return
        key = self._normalise_labels(labels or {})
        with self._lock:
            series = self._gauges.setdefault(name, {})
            key = self._bounded_key(series, key)
            series[key] = series.get(key, 0.0) + amount

    def observe_histogram(self, name: str, labels: Mapping[str, Any] | None, value: float) -> None:
        if not math.isfinite(value) or value < 0:
            value = 0.0
        key = self._normalise_labels(labels or {})
        with self._lock:
            series = self._histograms.setdefault(name, {})
            key = self._bounded_key(series, key)
            state = series.get(key)
            if state is None:
                state = _HistogramState()
                series[key] = state
            state.observe(value)

    def reset(self) -> None:
        """Clear all series. Intended for tests, not production use."""
        with self._lock:
            self._counters.clear()
            self._gauges.clear()
            self._histograms.clear()

    def render(self) -> str:
        """Render the registry in Prometheus text exposition format."""
        lines: list[str] = []
        with self._lock:
            counters = {name: dict(series) for name, series in self._counters.items()}
            gauges = {name: dict(series) for name, series in self._gauges.items()}
            histograms = {name: dict(series) for name, series in self._histograms.items()}

        for name in sorted(counters):
            lines.append(f"# HELP {name} {METRIC_HELP.get(name, name)}")
            lines.append(f"# TYPE {name} counter")
            for labels, value in sorted(counters[name].items()):
                lines.append(f"{name}{_render_labels(labels)} {_format_number(value)}")

        for name in sorted(gauges):
            lines.append(f"# HELP {name} {METRIC_HELP.get(name, name)}")
            lines.append(f"# TYPE {name} gauge")
            for labels, value in sorted(gauges[name].items()):
                lines.append(f"{name}{_render_labels(labels)} {_format_number(value)}")

        for name in sorted(histograms):
            lines.append(f"# HELP {name} {METRIC_HELP.get(name, name)}")
            lines.append(f"# TYPE {name} histogram")
            for labels, state in sorted(histograms[name].items()):
                for bound, count in zip(HISTOGRAM_BUCKETS, state.counts, strict=True):
                    lines.append(f"{name}_bucket{_render_labels_with_le(labels, bound)} {count}")
                lines.append(
                    f"{name}_bucket{_render_labels_with_le(labels, float('inf'))} {state.count}"
                )
                lines.append(f"{name}_sum{_render_labels(labels)} {_format_number(state.total)}")
                lines.append(f"{name}_count{_render_labels(labels)} {state.count}")

        return "\n".join(lines) + ("\n" if lines else "")


METRICS = MetricsRegistry()


def observe_http_request(
    *, method: str, route: str | None, status: int | str, duration_seconds: float
) -> None:
    method_label = normalise_http_method(method)
    route_label = normalise_http_route(route)
    status_label = normalise_status_code(status)
    METRICS.inc_counter(
        METRIC_HTTP_REQUESTS,
        {"method": method_label, "route": route_label, "status": status_label},
    )
    METRICS.observe_histogram(
        METRIC_HTTP_DURATION,
        {"method": method_label, "route": route_label},
        duration_seconds,
    )


def inc_http_in_flight() -> None:
    METRICS.inc_gauge(METRIC_HTTP_IN_FLIGHT, {}, amount=1.0)


def dec_http_in_flight() -> None:
    METRICS.inc_gauge(METRIC_HTTP_IN_FLIGHT, {}, amount=-1.0)


def record_rate_limit_rejection(bucket: str) -> None:
    METRICS.inc_counter(
        METRIC_RATE_LIMIT_REJECTIONS, {"bucket": _enum_label(bucket, _RATE_LIMIT_BUCKETS)}
    )


def record_rate_limit_backend_error(component: str) -> None:
    METRICS.inc_counter(
        METRIC_RATE_LIMIT_BACKEND_ERRORS,
        {"component": _enum_label(component, _RATE_LIMIT_COMPONENTS)},
    )


def record_webhook_event(event_type: str | None, outcome: str) -> None:
    METRICS.inc_counter(
        METRIC_WEBHOOK_EVENTS,
        {
            "event": normalise_webhook_event(event_type),
            "outcome": _enum_label(outcome, _WEBHOOK_OUTCOMES),
        },
    )


def record_readiness_check(check: str, result: str) -> None:
    METRICS.inc_counter(
        METRIC_READINESS_CHECKS,
        {
            "check": _enum_label(check, _READINESS_CHECKS),
            "result": _enum_label(result, _READINESS_RESULTS),
        },
    )


def record_investigation_outcome(mode: str, outcome: str) -> None:
    METRICS.inc_counter(
        METRIC_INVESTIGATION_OUTCOMES,
        {
            "mode": _enum_label(mode, _INVESTIGATION_MODES),
            "outcome": _enum_label(outcome, _INVESTIGATION_OUTCOMES),
        },
    )


def record_logs_purged(count: int) -> None:
    if count > 0:
        METRICS.inc_counter(METRIC_LOGS_PURGED, {}, amount=float(count))
