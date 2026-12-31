"""OpenTelemetry OTLP HTTP runtime (noop offline) and isolated Prometheus metrics registry."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

_NOOP_PROVIDER = trace.NoOpTracerProvider()


@dataclass(slots=True)
class TelemetryRuntime:
    """Isolated TracerProvider lifecycle using force_flush() instead of global shutdown()."""

    provider: TracerProvider | trace.NoOpTracerProvider
    otlp_enabled: bool

    def tracer(self, name: str) -> trace.Tracer:
        return self.provider.get_tracer(name)

    def force_flush(self, timeout_millis: int = 5000) -> bool:
        if isinstance(self.provider, TracerProvider):
            return bool(self.provider.force_flush(timeout_millis=timeout_millis))
        return True


def configure_telemetry(
    *,
    otlp_endpoint: str = "",
    service_name: str = "evalgate",
    set_global: bool = False,
) -> TelemetryRuntime:
    """Configure OTLP HTTP tracing only when OTEL_EXPORTER_OTLP_ENDPOINT is non-empty."""
    endpoint = otlp_endpoint.strip()
    if not endpoint:
        return TelemetryRuntime(provider=_NOOP_PROVIDER, otlp_enabled=False)
    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=endpoint, timeout=5)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    if set_global:
        trace.set_tracer_provider(provider)
    return TelemetryRuntime(provider=provider, otlp_enabled=True)


def get_tracer(name: str) -> trace.Tracer:
    """Return a tracer from the current provider (safe no-op when unconfigured)."""
    return trace.get_tracer(name)


class EvalGateMetrics:
    """Low-cardinality Prometheus metrics backed by an isolated CollectorRegistry."""

    def __init__(self) -> None:
        self._registry = CollectorRegistry()
        self._http_requests = Counter(
            "evalgate_http_requests_total",
            "Total HTTP requests by method, route template, and status class.",
            labelnames=("method", "route", "status_class"),
            registry=self._registry,
        )
        self._http_duration = Histogram(
            "evalgate_http_request_duration_seconds",
            "HTTP request latency seconds by method and route template.",
            labelnames=("method", "route"),
            registry=self._registry,
        )
        self._eval_runs = Counter(
            "evalgate_eval_runs_total",
            "Total evaluation runs executed by provider.",
            labelnames=("provider",),
            registry=self._registry,
        )
        self._eval_cost = Counter(
            "evalgate_eval_cost_usd_total",
            "Cumulative evaluation cost in USD by provider.",
            labelnames=("provider",),
            registry=self._registry,
        )
        self._gate_decisions = Counter(
            "evalgate_gate_decisions_total",
            "Total ratchet gate decisions by status.",
            labelnames=("status",),
            registry=self._registry,
        )
        self._outbox_pending = Gauge(
            "evalgate_outbox_jobs_pending",
            "Observed count of pending Transactional Outbox jobs.",
            registry=self._registry,
        )

    def record_http_request(
        self,
        *,
        method: str,
        route: str,
        status_code: int,
        duration_s: float,
    ) -> None:
        status_class = f"{status_code // 100}xx"
        self._http_requests.labels(method=method, route=route, status_class=status_class).inc()
        self._http_duration.labels(method=method, route=route).observe(max(0.0, duration_s))

    def record_eval_run(self, *, provider: str, cost_usd: Decimal) -> None:
        self._eval_runs.labels(provider=provider).inc()
        self._eval_cost.labels(provider=provider).inc(float(cost_usd))

    def record_gate_decision(self, *, status: str) -> None:
        self._gate_decisions.labels(status=status).inc()

    def set_outbox_pending(self, count: int) -> None:
        self._outbox_pending.set(max(0, count))

    def render(self) -> tuple[bytes, str]:
        return generate_latest(self._registry), CONTENT_TYPE_LATEST
