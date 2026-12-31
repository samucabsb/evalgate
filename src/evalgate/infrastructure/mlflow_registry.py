"""Lightweight MLflow REST client over httpx (zero mlflow/pandas/scipy runtime deps)."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from decimal import Decimal

import httpx

from evalgate.domain.models import format_decimal, quantize_decimal

ALLOWED_ALIASES = frozenset({"candidate", "staging", "production", "archived"})


@dataclass(frozen=True, slots=True)
class ExperimentSnapshot:
    """Immutable EvalGate run snapshot tracked in MLflow."""

    experiment_id: str
    run_name: str
    prompt_sha256: str
    dataset_sha256: str
    model_id: str
    usd_per_task: Decimal
    latency_p95_ms: Decimal
    faithfulness: Decimal


@dataclass(frozen=True, slots=True)
class ChampionChallengerComparison:
    """Exact Decimal deltas between champion and challenger runs."""

    champion_run_name: str
    challenger_run_name: str
    dataset_mismatch: bool
    usd_per_task_delta: Decimal
    latency_p95_ms_delta: Decimal
    faithfulness_delta: Decimal


def compare_champion_challenger(
    champion: ExperimentSnapshot,
    challenger: ExperimentSnapshot,
) -> ChampionChallengerComparison:
    """Compare USD/task, P95 latency, and faithfulness using 6dp Decimal arithmetic."""
    return ChampionChallengerComparison(
        champion_run_name=champion.run_name,
        challenger_run_name=challenger.run_name,
        dataset_mismatch=champion.dataset_sha256 != challenger.dataset_sha256,
        usd_per_task_delta=quantize_decimal(challenger.usd_per_task - champion.usd_per_task),
        latency_p95_ms_delta=quantize_decimal(challenger.latency_p95_ms - champion.latency_p95_ms),
        faithfulness_delta=quantize_decimal(challenger.faithfulness - champion.faithfulness),
    )


def _mlflow_param(name: str, value: str) -> dict[str, str]:
    return {"key": name, "value": value}


def _mlflow_metric(name: str, value: Decimal, timestamp_ms: int) -> dict[str, object]:
    return {"key": name, "value": float(value), "timestamp": timestamp_ms, "step": 0}


class MLflowRegistryClient:
    """Minimal async client targeting MLflow REST /api/2.0/mlflow/* endpoints."""

    def __init__(
        self,
        *,
        tracking_uri: str,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = tracking_uri.rstrip("/")
        self._timeout = timeout_seconds
        self._transport = transport

    @classmethod
    def from_env(cls) -> MLflowRegistryClient | None:
        """Return client only when MLFLOW_TRACKING_URI is set (zero test pollution, G4-01)."""
        uri = os.getenv("MLFLOW_TRACKING_URI", "").strip()
        if not uri:
            return None
        return cls(tracking_uri=uri)

    async def log_experiment_run(self, snapshot: ExperimentSnapshot) -> str:
        """Create, log params/metrics, and finish an MLflow run."""
        now_ms = int(time.time() * 1000)
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            created = await client.post(
                f"{self._base_url}/api/2.0/mlflow/runs/create",
                json={
                    "experiment_id": snapshot.experiment_id,
                    "run_name": snapshot.run_name,
                    "start_time": now_ms,
                },
            )
            created.raise_for_status()
            run_id = str(created.json()["run"]["info"]["run_id"])

            batch = await client.post(
                f"{self._base_url}/api/2.0/mlflow/runs/log-batch",
                json={
                    "run_id": run_id,
                    "params": [
                        _mlflow_param("prompt_sha256", snapshot.prompt_sha256),
                        _mlflow_param("dataset_sha256", snapshot.dataset_sha256),
                        _mlflow_param("model_id", snapshot.model_id),
                        _mlflow_param("usd_per_task_str", format_decimal(snapshot.usd_per_task)),
                    ],
                    "metrics": [
                        _mlflow_metric("usd_per_task", snapshot.usd_per_task, now_ms),
                        _mlflow_metric("latency_p95_ms", snapshot.latency_p95_ms, now_ms),
                        _mlflow_metric("faithfulness", snapshot.faithfulness, now_ms),
                    ],
                },
            )
            batch.raise_for_status()

            finished = await client.post(
                f"{self._base_url}/api/2.0/mlflow/runs/update",
                json={
                    "run_id": run_id,
                    "status": "FINISHED",
                    "end_time": int(time.time() * 1000),
                },
            )
            finished.raise_for_status()
            return run_id

    async def set_alias(self, *, model_name: str, alias: str, version: str) -> None:
        """Assign an approved lifecycle alias to a registered model/prompt version."""
        if alias not in ALLOWED_ALIASES:
            raise ValueError(
                f"unsupported alias '{alias}'; expected one of {sorted(ALLOWED_ALIASES)}"
            )
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            resp = await client.post(
                f"{self._base_url}/api/2.0/mlflow/registered-models/alias",
                json={"name": model_name, "alias": alias, "version": version},
            )
            resp.raise_for_status()
