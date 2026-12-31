"""Thin stdlib argparse CLI entrypoint for EvalGate."""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from evalgate.application.use_cases import (
    DEFAULT_PRICING,
    compare_run_artifacts,
    execute_eval_run,
    verify_artifacts,
)
from evalgate.domain.models import DomainValidationError, RatchetPolicy
from evalgate.infrastructure.integrity import (
    FileSystemArtifactReader,
    IntegrityError,
    load_golden_dataset,
    load_prompt_manifest,
    resolve_safe_path,
)
from evalgate.infrastructure.reporting import (
    load_pricing_table,
    load_ratchet_policy,
    load_run_artifact,
    render_comparison_json,
    render_comparison_markdown,
    render_run_markdown,
    run_artifact_to_json,
    write_immutable_text,
)
from evalgate.infrastructure.stub_provider import StubProvider

_RUN_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def build_parser() -> argparse.ArgumentParser:
    """Build the EvalGate CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="evalgate",
        description="Deterministic CI/CD evaluation gate for AI/LLM changes.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    verify_cmd = sub.add_parser(
        "verify-dataset",
        help="Verify SHA-256 sidecars for a Golden Dataset and prompt manifest.",
    )
    verify_cmd.add_argument("--root", type=Path, default=Path("."))
    verify_cmd.add_argument("--dataset", required=True)
    verify_cmd.add_argument("--manifest", required=True)

    run_cmd = sub.add_parser(
        "run",
        help="Run a deterministic offline evaluation suite and write immutable reports.",
    )
    run_cmd.add_argument("--provider", choices=("stub",), default="stub")
    run_cmd.add_argument("--root", type=Path, default=Path("."))
    run_cmd.add_argument("--dataset", required=True)
    run_cmd.add_argument("--manifest", required=True)
    run_cmd.add_argument("--out", type=Path, required=True)
    run_cmd.add_argument("--run-id", required=True)
    run_cmd.add_argument("--repeats", type=int, default=1)
    run_cmd.add_argument("--seed", type=int, default=42)
    run_cmd.add_argument("--pricing", type=Path)
    run_cmd.add_argument("--k", type=int, default=5)

    cmp_cmd = sub.add_parser(
        "compare",
        help="Compare baseline vs candidate run artifacts using ratchet gating.",
    )
    cmp_cmd.add_argument("--baseline", type=Path, required=True)
    cmp_cmd.add_argument("--candidate", type=Path, required=True)
    cmp_cmd.add_argument("--policy", type=Path)
    cmp_cmd.add_argument("--allow-dataset-mismatch", action="store_true")
    cmp_cmd.add_argument("--strict-warn", action="store_true")
    cmp_cmd.add_argument("--format", choices=("json", "markdown"), default="markdown")

    return parser


def _handle_verify(args: argparse.Namespace) -> int:
    reader = FileSystemArtifactReader(args.root)
    summary = verify_artifacts(
        reader,
        dataset_path=args.dataset,
        manifest_path=args.manifest,
    )
    print(f"VERIFIED dataset={summary.dataset_sha256} manifest={summary.manifest_sha256}")
    return 0


def _handle_run(args: argparse.Namespace) -> int:
    if not _RUN_ID_RE.fullmatch(args.run_id):
        raise DomainValidationError("invalid run_id: must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}")
    json_path = resolve_safe_path(args.out, f"{args.run_id}.json")
    md_path = resolve_safe_path(args.out, f"{args.run_id}.md")
    if json_path.exists() or md_path.exists():
        raise FileExistsError(f"report already exists for run_id '{args.run_id}'")

    if args.k < 1 or args.k > 100:
        raise DomainValidationError("k must be an integer between 1 and 100")
    pricing = DEFAULT_PRICING if args.pricing is None else load_pricing_table(args.pricing)
    reader = FileSystemArtifactReader(args.root)
    cases, dataset_sha = load_golden_dataset(reader, args.dataset)
    _manifest, manifest_sha = load_prompt_manifest(reader, args.manifest)
    provider = StubProvider()
    artifact = execute_eval_run(
        run_id=args.run_id,
        provider_name=args.provider,
        provider=provider,
        cases=cases,
        dataset_sha256=dataset_sha,
        manifest_sha256=manifest_sha,
        pricing=pricing,
        repeats=args.repeats,
        seed=args.seed,
        k=args.k,
    )
    write_immutable_text(json_path, run_artifact_to_json(artifact))
    write_immutable_text(md_path, render_run_markdown(artifact))
    print(f"SAVED {json_path} {md_path}")
    return 0


def _handle_compare(args: argparse.Namespace) -> int:
    baseline = load_run_artifact(args.baseline)
    candidate = load_run_artifact(args.candidate)
    policy = RatchetPolicy() if args.policy is None else load_ratchet_policy(args.policy)
    report = compare_run_artifacts(
        baseline,
        candidate,
        policy,
        allow_dataset_mismatch=args.allow_dataset_mismatch,
        strict_warn=args.strict_warn,
    )
    output = (
        render_comparison_json(report)
        if args.format == "json"
        else render_comparison_markdown(report)
    )
    sys.stdout.write(output)
    return report.decision.exit_code


def main(argv: Sequence[str] | None = None) -> int:
    """Execute the EvalGate CLI and return an explicit process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "verify-dataset":
            return _handle_verify(args)
        if args.command == "run":
            return _handle_run(args)
        return _handle_compare(args)
    except (IntegrityError, DomainValidationError, FileExistsError, OSError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
