"""End-to-end CLI integration tests using the minimal synthetic Golden Set fixture."""

import hashlib
import json
import time
from decimal import Decimal
from pathlib import Path

import pytest

from evalgate.application.use_cases import execute_eval_run
from evalgate.cli import main
from evalgate.domain.models import EvalCase, PricingTable
from evalgate.infrastructure.stub_provider import StubProvider

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "minimal_golden"


def _write_sha256_sidecar(path: Path, text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    path.with_name(path.name + ".sha256").write_bytes(f"{digest}  {path.name}\n".encode())
    return digest


def test_cli_help_lists_all_subcommands(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    out = capsys.readouterr().out
    assert "verify-dataset" in out
    assert "run" in out
    assert "compare" in out


def test_cli_verify_dataset_pass_and_tamper_fail(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ok_code = main(
        [
            "verify-dataset",
            "--root",
            str(FIXTURE_DIR),
            "--dataset",
            "golden.jsonl",
            "--manifest",
            "manifest.json",
        ]
    )
    assert ok_code == 0
    assert "VERIFIED" in capsys.readouterr().out

    # Tampered dataset must fail closed
    tampered = tmp_path / "golden.jsonl"
    tampered.write_bytes(b'{"case_id":"x","query":"tampered"}\n')
    (tmp_path / "golden.jsonl.sha256").write_bytes(
        (FIXTURE_DIR / "golden.jsonl.sha256").read_bytes()
    )
    (tmp_path / "manifest.json").write_bytes((FIXTURE_DIR / "manifest.json").read_bytes())
    (tmp_path / "manifest.json.sha256").write_bytes(
        (FIXTURE_DIR / "manifest.json.sha256").read_bytes()
    )

    fail_code = main(
        [
            "verify-dataset",
            "--root",
            str(tmp_path),
            "--dataset",
            "golden.jsonl",
            "--manifest",
            "manifest.json",
        ]
    )
    assert fail_code == 1
    assert "mismatch" in capsys.readouterr().err.lower()


def test_cli_run_writes_immutable_lf_reports_and_refuses_overwrite(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out_dir = tmp_path / "reports"
    args = [
        "run",
        "--provider",
        "stub",
        "--root",
        str(FIXTURE_DIR),
        "--dataset",
        "golden.jsonl",
        "--manifest",
        "manifest.json",
        "--out",
        str(out_dir),
        "--run-id",
        "base-run",
        "--repeats",
        "2",
        "--seed",
        "42",
    ]
    assert main(args) == 0
    capsys.readouterr()

    json_path = out_dir / "base-run.json"
    md_path = out_dir / "base-run.md"
    assert json_path.is_file()
    assert md_path.is_file()

    # Canonical LF without BOM
    raw_json = json_path.read_bytes()
    assert b"\r" not in raw_json
    assert not raw_json.startswith(b"\xef\xbb\xbf")
    parsed = json.loads(raw_json.decode("utf-8"))
    # G-07: Decimal values serialized as 6dp strings
    assert isinstance(parsed["cost_report"]["total_usd"], str)
    assert parsed["cost_report"]["total_usd"].count(".") == 1
    assert len(parsed["cost_report"]["total_usd"].split(".")[1]) == 6

    # Refusing overwrite preserves historical evidence
    assert main(args) == 1
    assert "exists" in capsys.readouterr().err.lower()


def test_cli_run_rejects_traversal_run_id_and_preexisting_md(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out_dir = tmp_path / "safe_out"
    bad_id_code = main(
        [
            "run",
            "--provider",
            "stub",
            "--root",
            str(FIXTURE_DIR),
            "--dataset",
            "golden.jsonl",
            "--manifest",
            "manifest.json",
            "--out",
            str(out_dir),
            "--run-id",
            "../escape",
        ]
    )
    assert bad_id_code == 1
    assert "run_id" in capsys.readouterr().err.lower()
    assert not (tmp_path / "escape.json").exists()

    # Pre-existing .md must block BEFORE writing .json (no partial state)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "partial.md").write_bytes(b"# existing\n")
    preexisting_md_code = main(
        [
            "run",
            "--provider",
            "stub",
            "--root",
            str(FIXTURE_DIR),
            "--dataset",
            "golden.jsonl",
            "--manifest",
            "manifest.json",
            "--out",
            str(out_dir),
            "--run-id",
            "partial",
        ]
    )
    assert preexisting_md_code == 1
    assert "exists" in capsys.readouterr().err.lower()
    assert not (out_dir / "partial.json").exists()


def test_cli_compare_json_markdown_and_dataset_mismatch_g02(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    out_dir = tmp_path / "runs"
    for run_id, seed in (("base", "42"), ("cand", "43")):
        assert (
            main(
                [
                    "run",
                    "--provider",
                    "stub",
                    "--root",
                    str(FIXTURE_DIR),
                    "--dataset",
                    "golden.jsonl",
                    "--manifest",
                    "manifest.json",
                    "--out",
                    str(out_dir),
                    "--run-id",
                    run_id,
                    "--repeats",
                    "2",
                    "--seed",
                    seed,
                ]
            )
            == 0
        )
    capsys.readouterr()

    base_json = out_dir / "base.json"
    cand_json = out_dir / "cand.json"
    policy_json = FIXTURE_DIR / "policy.json"

    assert (
        main(
            [
                "compare",
                "--baseline",
                str(base_json),
                "--candidate",
                str(cand_json),
                "--policy",
                str(policy_json),
                "--format",
                "json",
            ]
        )
        == 0
    )
    cmp_payload = json.loads(capsys.readouterr().out)
    assert cmp_payload["status"] == "PASS"
    assert cmp_payload["exit_code"] == 0

    assert (
        main(
            [
                "compare",
                "--baseline",
                str(base_json),
                "--candidate",
                str(cand_json),
                "--policy",
                str(policy_json),
                "--format",
                "markdown",
            ]
        )
        == 0
    )
    md_out = capsys.readouterr().out
    assert "EvalGate Comparison" in md_out
    assert "PASS" in md_out

    # Create a second dataset with a different SHA-256 to verify G-02
    alt_dir = tmp_path / "alt_ds"
    alt_dir.mkdir()
    alt_text = (
        '{"case_id":"alt-1","query":"q","relevant_doc_ids":["d1"],'
        '"evidence_ids":[],"expected_schema":[],"required_patterns":[],"forbidden_patterns":[]}\n'
    )
    alt_ds = alt_dir / "golden.jsonl"
    alt_ds.write_bytes(alt_text.encode("utf-8"))
    _write_sha256_sidecar(alt_ds, alt_text)
    (alt_dir / "manifest.json").write_bytes((FIXTURE_DIR / "manifest.json").read_bytes())
    (alt_dir / "manifest.json.sha256").write_bytes(
        (FIXTURE_DIR / "manifest.json.sha256").read_bytes()
    )

    assert (
        main(
            [
                "run",
                "--provider",
                "stub",
                "--root",
                str(alt_dir),
                "--dataset",
                "golden.jsonl",
                "--manifest",
                "manifest.json",
                "--out",
                str(out_dir),
                "--run-id",
                "alt",
                "--repeats",
                "2",
                "--seed",
                "44",
            ]
        )
        == 0
    )
    capsys.readouterr()

    # Blocked by default on mismatched dataset hash
    assert (
        main(
            [
                "compare",
                "--baseline",
                str(base_json),
                "--candidate",
                str(out_dir / "alt.json"),
                "--policy",
                str(policy_json),
                "--format",
                "json",
            ]
        )
        == 1
    )
    blocked = json.loads(capsys.readouterr().out)
    assert blocked["status"] == "BLOCK"
    assert blocked["dataset_mismatch"] is True

    # Override emits WARN with both hashes
    assert (
        main(
            [
                "compare",
                "--baseline",
                str(base_json),
                "--candidate",
                str(out_dir / "alt.json"),
                "--policy",
                str(policy_json),
                "--allow-dataset-mismatch",
                "--format",
                "json",
            ]
        )
        == 0
    )
    warned = json.loads(capsys.readouterr().out)
    assert warned["status"] == "WARN"
    assert warned["dataset_mismatch"] is True
    assert warned["baseline_dataset_sha256"] != warned["candidate_dataset_sha256"]

    # --strict-warn upgrades WARN exit code to 1
    assert (
        main(
            [
                "compare",
                "--baseline",
                str(base_json),
                "--candidate",
                str(out_dir / "alt.json"),
                "--policy",
                str(policy_json),
                "--allow-dataset-mismatch",
                "--strict-warn",
                "--format",
                "json",
            ]
        )
        == 1
    )
    strict = json.loads(capsys.readouterr().out)
    assert strict["status"] == "WARN"
    assert strict["exit_code"] == 1


def test_smoke_benchmark_100_cases_x_3_repeats_under_500ms() -> None:
    cases = tuple(
        EvalCase(
            case_id=f"bench-{i:03d}",
            query=f"Query {i}",
            relevant_doc_ids=(f"doc-{i}",),
            evidence_ids=(f"ev-{i}",),
            expected_schema=(("answer", "str"),),
        )
        for i in range(100)
    )
    pricing = PricingTable(
        input_per_1m=Decimal("1.00"),
        cached_input_per_1m=Decimal("0.25"),
        output_per_1m=Decimal("4.00"),
    )
    provider = StubProvider()

    start = time.perf_counter()
    artifact = execute_eval_run(
        run_id="bench",
        provider_name="stub",
        provider=provider,
        cases=cases,
        dataset_sha256="a" * 64,
        manifest_sha256="b" * 64,
        pricing=pricing,
        repeats=3,
        seed=42,
    )
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert artifact.cost_report.task_count == 300
    assert elapsed_ms < 500, f"expected < 500 ms, took {elapsed_ms:.1f} ms"


def test_cli_run_pricing_and_k_flags(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    pricing_file = tmp_path / "pricing.json"
    pricing_file.write_text(
        json.dumps(
            {
                "input_per_1m": "2.00",
                "cached_input_per_1m": "0.50",
                "output_per_1m": "8.00",
            }
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    out_dir = tmp_path / "priced_out"
    code = main(
        [
            "run",
            "--provider",
            "stub",
            "--root",
            str(FIXTURE_DIR),
            "--dataset",
            "golden.jsonl",
            "--manifest",
            "manifest.json",
            "--out",
            str(out_dir),
            "--run-id",
            "priced-k3",
            "--pricing",
            str(pricing_file),
            "--k",
            "3",
        ]
    )
    assert code == 0, capsys.readouterr().err
    artifact = json.loads((out_dir / "priced-k3.json").read_text(encoding="utf-8"))
    assert Decimal(artifact["cost_report"]["total_usd"]) > Decimal("0")
    assert "recall@3" in artifact["metric_samples"]

    # Float pricing is forbidden (must be Decimal string)
    bad_pricing = tmp_path / "bad_pricing.json"
    bad_pricing.write_text(
        '{"input_per_1m": 2.0, "cached_input_per_1m": "0.5", "output_per_1m": "8.0"}\n',
        encoding="utf-8",
    )
    assert (
        main(
            [
                "run",
                "--provider",
                "stub",
                "--root",
                str(FIXTURE_DIR),
                "--dataset",
                "golden.jsonl",
                "--manifest",
                "manifest.json",
                "--out",
                str(out_dir),
                "--run-id",
                "bad-price",
                "--pricing",
                str(bad_pricing),
            ]
        )
        == 1
    )
    # Invalid --k exits 1
    assert (
        main(
            [
                "run",
                "--provider",
                "stub",
                "--root",
                str(FIXTURE_DIR),
                "--dataset",
                "golden.jsonl",
                "--manifest",
                "manifest.json",
                "--out",
                str(out_dir),
                "--run-id",
                "bad-k",
                "--k",
                "0",
            ]
        )
        == 1
    )
