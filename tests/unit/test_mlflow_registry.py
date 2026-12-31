"""Offline unit tests for the lightweight MLflow REST registry client (httpx.MockTransport)."""

from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest

from evalgate.infrastructure.mlflow_registry import (
    ExperimentSnapshot,
    MLflowRegistryClient,
    compare_champion_challenger,
)


def test_mlflow_client_from_env_returns_none_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    assert MLflowRegistryClient.from_env() is None

    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000")
    client = MLflowRegistryClient.from_env()
    assert client is not None


async def test_mlflow_client_logs_run_and_sets_valid_alias() -> None:
    requests: list[tuple[str, str, dict[str, object]]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else {}
        requests.append((request.method, request.url.path, body))
        if request.url.path.endswith("/runs/create"):
            return httpx.Response(200, json={"run": {"info": {"run_id": "mlf-run-123"}}})
        return httpx.Response(200, json={})

    client = MLflowRegistryClient(
        tracking_uri="http://mlflow.local:5000",
        transport=httpx.MockTransport(_handler),
    )
    snap = ExperimentSnapshot(
        experiment_id="1",
        run_name="cand-v2",
        prompt_sha256="a" * 64,
        dataset_sha256="b" * 64,
        model_id="stub-v2",
        usd_per_task=Decimal("0.001250"),
        latency_p95_ms=Decimal("120.500000"),
        faithfulness=Decimal("0.920000"),
    )
    run_id = await client.log_experiment_run(snap)
    assert run_id == "mlf-run-123"
    assert [path for _, path, _ in requests] == [
        "/api/2.0/mlflow/runs/create",
        "/api/2.0/mlflow/runs/log-batch",
        "/api/2.0/mlflow/runs/update",
    ]
    batch_body = requests[1][2]
    assert "params" in batch_body and "metrics" in batch_body

    await client.set_alias(model_name="evalgate-rag", alias="candidate", version="2")
    assert requests[-1][1] == "/api/2.0/mlflow/registered-models/alias"

    with pytest.raises(ValueError, match="alias"):
        await client.set_alias(model_name="evalgate-rag", alias="invalid-alias", version="2")


def test_compare_champion_challenger_uses_6dp_decimal_deltas() -> None:
    champion = ExperimentSnapshot(
        experiment_id="1",
        run_name="champion",
        prompt_sha256="a" * 64,
        dataset_sha256="c" * 64,
        model_id="model-a",
        usd_per_task=Decimal("0.002000"),
        latency_p95_ms=Decimal("200.000000"),
        faithfulness=Decimal("0.900000"),
    )
    challenger = ExperimentSnapshot(
        experiment_id="1",
        run_name="challenger",
        prompt_sha256="d" * 64,
        dataset_sha256="c" * 64,
        model_id="model-b",
        usd_per_task=Decimal("0.001500"),
        latency_p95_ms=Decimal("180.250000"),
        faithfulness=Decimal("0.930000"),
    )
    cmp_res = compare_champion_challenger(champion, challenger)
    assert cmp_res.usd_per_task_delta == Decimal("-0.000500")
    assert cmp_res.latency_p95_ms_delta == Decimal("-19.750000")
    assert cmp_res.faithfulness_delta == Decimal("0.030000")
    assert cmp_res.dataset_mismatch is False
