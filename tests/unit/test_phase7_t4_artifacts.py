"""Offline tests for Grafana dashboard metric match and compose observability pins."""

from __future__ import annotations

import json
import re
from pathlib import Path

from evalgate.infrastructure.observability import EvalGateMetrics

_METRIC_RE = re.compile(r"\bevalgate_[a-z0-9_]+\b")
_DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")


def test_grafana_dashboard_references_only_real_evalgate_metrics() -> None:
    metrics = EvalGateMetrics()
    metrics.record_http_request(
        method="GET", route="/health/live", status_code=200, duration_s=0.01
    )
    rendered = metrics.render()[0].decode("utf-8")
    exported: set[str] = set(_METRIC_RE.findall(rendered))

    dashboard = json.loads(
        Path("monitoring/grafana/evalgate-overview.json").read_text(encoding="utf-8")
    )
    queried: set[str] = set()
    for panel in dashboard["panels"]:
        for target in panel.get("targets", ()):
            queried.update(_METRIC_RE.findall(target.get("expr", "")))

    assert queried, "Grafana dashboard must query at least one evalgate_* metric"
    missing = sorted(queried - exported)
    assert not missing, f"Grafana dashboard references unknown metrics: {missing}"


def test_compose_observability_images_are_all_digest_pinned() -> None:
    text = Path("compose.yaml").read_text(encoding="utf-8")
    for expected in (
        "ghcr.io/mlflow/mlflow:v3.19.0@sha256:",
        "prom/prometheus:v3.17.0@sha256:",
        "grafana/tempo:3.1.2@sha256:",
        "grafana/grafana:13.4.1@sha256:",
    ):
        assert expected in text
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("image:") and any(
            name in stripped for name in ("mlflow", "prometheus", "tempo", "grafana")
        ):
            img = stripped.split("image:", maxsplit=1)[1].strip()
            assert _DIGEST_RE.search(img), f"Unpinned observability image: {img}"
