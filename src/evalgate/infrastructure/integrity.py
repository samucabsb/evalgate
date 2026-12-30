"""Canonical UTF-8/LF SHA-256 integrity verification and dataset/manifest loaders."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from evalgate.application.ports import ArtifactReaderPort, VerifiedArtifact
from evalgate.domain.models import DomainValidationError, EvalCase, require_finite_decimal

DEFAULT_MAX_ARTIFACT_BYTES = 10 * 1024 * 1024
_MAX_SIDECAR_BYTES = 4096
_UTF8_BOM = b"\xef\xbb\xbf"
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


class IntegrityError(ValueError):
    """Raised when artifact path safety, encoding, SHA-256, or format checks fail."""


@dataclass(frozen=True, slots=True)
class PromptManifest:
    """Immutable metadata describing the evaluated prompt/model configuration."""

    prompt_id: str
    version: str
    model_id: str
    temperature: Decimal
    max_output_tokens: int


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-RFC 8259 JSON constant: {token}")


def _parse_json_strict(text: str, context: str) -> Any:
    try:
        return json.loads(text, parse_constant=_reject_json_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise IntegrityError(f"invalid JSON in {context}: {exc}") from exc


def canonicalize_utf8_lf(raw: bytes) -> str:
    """Decode strict UTF-8 (forbidding BOM) and normalize line endings to LF."""
    if raw.startswith(_UTF8_BOM):
        raise IntegrityError("UTF-8 BOM is forbidden; save artifact as UTF-8 without BOM")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise IntegrityError(f"artifact must be valid UTF-8: {exc}") from exc
    return text.replace("\r\n", "\n").replace("\r", "\n")


def compute_canonical_sha256(raw: bytes) -> str:
    """Compute lowercase SHA-256 hex digest over canonical UTF-8/LF bytes."""
    canonical = canonicalize_utf8_lf(raw)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def resolve_safe_path(root: Path, target_path: str | Path) -> Path:
    """Resolve a path inside root, rejecting traversal and escaping symlinks."""
    resolved_root = root.resolve()
    candidate = Path(target_path)
    joined = candidate if candidate.is_absolute() else resolved_root / candidate
    resolved = joined.resolve()
    if not resolved.is_relative_to(resolved_root):
        raise IntegrityError(f"path escapes workspace root: {target_path}")
    return resolved


def _parse_sidecar_sha256(sidecar_path: Path) -> str:
    if not sidecar_path.is_file():
        raise IntegrityError(f"missing .sha256 sidecar: {sidecar_path.name}")
    size = sidecar_path.stat().st_size
    if size > _MAX_SIDECAR_BYTES:
        raise IntegrityError(
            f".sha256 sidecar exceeds max size limit ({size} > {_MAX_SIDECAR_BYTES} bytes)"
        )
    text = canonicalize_utf8_lf(sidecar_path.read_bytes()).strip()
    if not text:
        raise IntegrityError(f"empty .sha256 sidecar: {sidecar_path.name}")
    first_token = text.split()[0]
    if not _SHA256_RE.fullmatch(first_token):
        raise IntegrityError(f"malformed sha256 digest in {sidecar_path.name}")
    return first_token


class FileSystemArtifactReader:
    """Filesystem implementation of ArtifactReaderPort with fail-closed SHA-256 checks."""

    def __init__(self, root: Path, *, max_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES) -> None:
        if isinstance(max_bytes, bool) or max_bytes < 1:
            raise IntegrityError("max_bytes must be a positive integer")
        self._root = root.resolve()
        self._max_bytes = max_bytes

    def read_verified(self, relative_path: str) -> VerifiedArtifact:
        """Read a file safely inside root and verify its canonical LF SHA-256 sidecar."""
        artifact_path = resolve_safe_path(self._root, relative_path)
        if not artifact_path.is_file():
            raise IntegrityError(f"artifact not found: {relative_path}")

        size = artifact_path.stat().st_size
        if size > self._max_bytes:
            raise IntegrityError(
                f"artifact exceeds max size limit ({size} > {self._max_bytes} bytes)"
            )

        sidecar_path = resolve_safe_path(
            self._root, artifact_path.with_name(artifact_path.name + ".sha256")
        )
        expected_sha = _parse_sidecar_sha256(sidecar_path)
        canonical_text = canonicalize_utf8_lf(artifact_path.read_bytes())
        actual_sha = hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(actual_sha, expected_sha):
            raise IntegrityError(f"sha256 mismatch for {relative_path}")

        return VerifiedArtifact(path=relative_path, sha256=actual_sha, content=canonical_text)


def _as_str_tuple(raw: Any, field_name: str, context: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise IntegrityError(f"{field_name} must be a list of strings in {context}")
    return tuple(raw)


def _as_schema_tuple(raw: Any, context: str) -> tuple[tuple[str, str], ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise IntegrityError(f"expected_schema must be a list of [key, type] pairs in {context}")
    pairs: list[tuple[str, str]] = []
    for item in raw:
        if (
            not isinstance(item, list)
            or len(item) != 2
            or not isinstance(item[0], str)
            or not isinstance(item[1], str)
        ):
            raise IntegrityError(f"expected_schema entry must be [str, str] in {context}")
        pairs.append((item[0], item[1]))
    return tuple(pairs)


def load_golden_dataset(
    reader: ArtifactReaderPort,
    relative_path: str,
) -> tuple[tuple[EvalCase, ...], str]:
    """Load and cryptographically verify a Golden Set JSONL file."""
    artifact = reader.read_verified(relative_path)
    cases: list[EvalCase] = []
    seen_ids: set[str] = set()

    for line_no, raw_line in enumerate(artifact.content.split("\n"), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        context = f"{relative_path} line {line_no}"
        payload = _parse_json_strict(stripped, context)
        if not isinstance(payload, dict):
            raise IntegrityError(f"JSONL row must be an object in {context}")
        case_id = payload.get("case_id")
        query = payload.get("query")
        if not isinstance(case_id, str) or not isinstance(query, str):
            raise IntegrityError(f"missing string case_id/query in {context}")
        if case_id in seen_ids:
            raise IntegrityError(f"duplicate case_id '{case_id}' in {context}")
        seen_ids.add(case_id)
        try:
            cases.append(
                EvalCase(
                    case_id=case_id,
                    query=query,
                    relevant_doc_ids=_as_str_tuple(
                        payload.get("relevant_doc_ids"), "relevant_doc_ids", context
                    ),
                    evidence_ids=_as_str_tuple(
                        payload.get("evidence_ids"), "evidence_ids", context
                    ),
                    expected_schema=_as_schema_tuple(payload.get("expected_schema"), context),
                    required_patterns=_as_str_tuple(
                        payload.get("required_patterns"), "required_patterns", context
                    ),
                    forbidden_patterns=_as_str_tuple(
                        payload.get("forbidden_patterns"), "forbidden_patterns", context
                    ),
                )
            )
        except DomainValidationError as exc:
            raise IntegrityError(f"invalid EvalCase in {context}: {exc}") from exc

    if not cases:
        raise IntegrityError(f"dataset is empty: {relative_path}")
    return tuple(cases), artifact.sha256


def load_prompt_manifest(
    reader: ArtifactReaderPort,
    relative_path: str,
) -> tuple[PromptManifest, str]:
    """Load and cryptographically verify a PromptManifest JSON file."""
    artifact = reader.read_verified(relative_path)
    payload = _parse_json_strict(artifact.content, relative_path)
    if not isinstance(payload, dict):
        raise IntegrityError(f"manifest root must be a JSON object: {relative_path}")

    required = ("prompt_id", "version", "model_id", "temperature", "max_output_tokens")
    missing = [key for key in required if key not in payload]
    if missing:
        raise IntegrityError(f"missing manifest fields: {', '.join(missing)}")

    prompt_id = payload["prompt_id"]
    version = payload["version"]
    model_id = payload["model_id"]
    for field_name, value in (
        ("prompt_id", prompt_id),
        ("version", version),
        ("model_id", model_id),
    ):
        if not isinstance(value, str) or not value.strip():
            raise IntegrityError(f"manifest field '{field_name}' must be a non-empty string")

    try:
        temperature = require_finite_decimal(Decimal(str(payload["temperature"])), "temperature")
    except (InvalidOperation, DomainValidationError) as exc:
        raise IntegrityError(f"invalid manifest temperature: {exc}") from exc

    max_tokens = payload["max_output_tokens"]
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1:
        raise IntegrityError("max_output_tokens must be a positive integer")

    return (
        PromptManifest(
            prompt_id=prompt_id,
            version=version,
            model_id=model_id,
            temperature=temperature,
            max_output_tokens=max_tokens,
        ),
        artifact.sha256,
    )
