"""Unit tests for strict RFC 8259 report and policy loading."""

import json
from pathlib import Path
from typing import Any

import pytest

from evalgate.infrastructure.integrity import IntegrityError
from evalgate.infrastructure.reporting import load_ratchet_policy, load_run_artifact


def _valid_run_dict() -> dict[str, Any]:
    return {
        "run_id": "run-1",
        "provider": "stub",
        "dataset_sha256": "a" * 64,
        "manifest_sha256": "b" * 64,
        "created_at": "2026-12-30T17:00:00+00:00",
        "repeats": 1,
        "seed": 42,
        "case_count": 1,
        "latency_p50_ms": "100.000000",
        "latency_p95_ms": "100.000000",
        "cost_report": {
            "task_count": 1,
            "succeeded_tasks": 1,
            "tokens_in": 100,
            "tokens_out": 50,
            "cached_tokens": 0,
            "cache_hit_ratio": "0.000000",
            "total_usd": "0.000100",
            "usd_per_task": "0.000100",
            "cost_per_successful_task": "0.000100",
        },
        "metric_samples": {"recall@5": ["1.000000"]},
        "case_outcomes": [{"case_id": "c-1", "passed": True}],
    }


def _write_json(path: Path, payload: Any) -> Path:
    path.write_bytes((json.dumps(payload) + "\n").encode("utf-8"))
    return path


def test_load_run_artifact_rejects_missing_keys_wrong_types_and_oversized(tmp_path: Path) -> None:
    # Missing key -> IntegrityError (never raw KeyError)
    missing = _valid_run_dict()
    del missing["provider"]
    with pytest.raises(IntegrityError, match="missing"):
        load_run_artifact(_write_json(tmp_path / "missing.json", missing))

    # bool as int -> IntegrityError (never int(True))
    bool_int = _valid_run_dict()
    bool_int["cost_report"]["task_count"] = True
    with pytest.raises(IntegrityError, match="task_count"):
        load_run_artifact(_write_json(tmp_path / "bool_int.json", bool_int))

    # Non-string run_id -> IntegrityError
    bad_id = _valid_run_dict()
    bad_id["run_id"] = 123
    with pytest.raises(IntegrityError, match="run_id"):
        load_run_artifact(_write_json(tmp_path / "bad_id.json", bad_id))

    # Invalid ISO timestamp -> IntegrityError
    bad_ts = _valid_run_dict()
    bad_ts["created_at"] = "not-a-timestamp"
    with pytest.raises(IntegrityError, match="created_at"):
        load_run_artifact(_write_json(tmp_path / "bad_ts.json", bad_ts))

    # Non-object root -> IntegrityError
    with pytest.raises(IntegrityError, match="object"):
        load_run_artifact(_write_json(tmp_path / "array.json", [1, 2, 3]))

    # Oversized file -> IntegrityError
    valid_path = _write_json(tmp_path / "valid.json", _valid_run_dict())
    with pytest.raises(IntegrityError, match="exceeds"):
        load_run_artifact(valid_path, max_bytes=32)


def test_load_ratchet_policy_rejects_invalid_shapes_and_incoherent_floor(tmp_path: Path) -> None:
    with pytest.raises(IntegrityError, match="thresholds"):
        load_ratchet_policy(_write_json(tmp_path / "bad_th.json", {"thresholds": []}))

    with pytest.raises(IntegrityError, match="known_failure"):
        load_ratchet_policy(_write_json(tmp_path / "bad_kf.json", {"known_failure": [123]}))

    with pytest.raises(IntegrityError, match="lower_is_better"):
        load_ratchet_policy(_write_json(tmp_path / "bad_lib.json", {"lower_is_better": "x"}))

    with pytest.raises(IntegrityError, match="known_floor"):
        load_ratchet_policy(
            _write_json(
                tmp_path / "incoherent.json",
                {
                    "thresholds": {"recall@5": "0.800000"},
                    "known_floor": {"recall@5": "0.900000"},
                },
            )
        )
