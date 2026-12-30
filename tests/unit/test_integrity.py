"""Unit tests for canonical UTF-8/LF SHA-256 verification and artifact loaders."""

import hashlib
import json
from decimal import Decimal
from pathlib import Path

import pytest

from evalgate.application.ports import ArtifactReaderPort, VerifiedArtifact
from evalgate.infrastructure.integrity import (
    DEFAULT_MAX_ARTIFACT_BYTES,
    FileSystemArtifactReader,
    IntegrityError,
    PromptManifest,
    canonicalize_utf8_lf,
    compute_canonical_sha256,
    load_golden_dataset,
    load_prompt_manifest,
    resolve_safe_path,
)


def _write_lf(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


def _write_sidecar(path: Path, canonical_text: str) -> str:
    digest = hashlib.sha256(canonical_text.encode("utf-8")).hexdigest()
    path.with_name(path.name + ".sha256").write_bytes(f"{digest}  {path.name}\n".encode())
    return digest


def _sample_case_json(case_id: str = "case-1") -> str:
    return json.dumps(
        {
            "case_id": case_id,
            "query": "Is a guarantor required?",
            "relevant_doc_ids": ["doc-1"],
            "evidence_ids": ["art-4"],
            "expected_schema": [["answer", "str"]],
            "required_patterns": ["(?i)guarantor"],
            "forbidden_patterns": [],
        }
    )


def _sample_manifest_json() -> str:
    return json.dumps(
        {
            "prompt_id": "rag-qa",
            "version": "1.0.0",
            "model_id": "stub-v1",
            "temperature": "0",
            "max_output_tokens": 256,
        }
    )


def test_filesystem_reader_satisfies_port_and_verifies_lf_and_crlf(tmp_path: Path) -> None:
    reader: ArtifactReaderPort = FileSystemArtifactReader(tmp_path)
    lf_text = _sample_case_json("c-1") + "\n" + _sample_case_json("c-2") + "\n"
    dataset = tmp_path / "golden.jsonl"
    _write_lf(dataset, lf_text)
    expected_sha = _write_sidecar(dataset, lf_text)

    artifact = reader.read_verified("golden.jsonl")
    assert isinstance(artifact, VerifiedArtifact)
    assert artifact.sha256 == expected_sha
    assert artifact.content == lf_text
    assert "\r" not in artifact.content

    # CRLF copy must produce identical canonical LF SHA-256 (Windows <-> Ubuntu CI)
    crlf_file = tmp_path / "golden_crlf.jsonl"
    crlf_file.write_bytes(lf_text.replace("\n", "\r\n").encode("utf-8"))
    crlf_sidecar = crlf_file.with_name(crlf_file.name + ".sha256")
    crlf_sidecar.write_bytes(f"{expected_sha}  {crlf_file.name}\n".encode())
    assert compute_canonical_sha256(crlf_file.read_bytes()) == expected_sha
    assert reader.read_verified("golden_crlf.jsonl").sha256 == expected_sha


def test_reader_fails_closed_on_tamper_missing_or_malformed_sidecar(tmp_path: Path) -> None:
    reader = FileSystemArtifactReader(tmp_path)
    content = _sample_case_json() + "\n"
    dataset = tmp_path / "golden.jsonl"
    _write_lf(dataset, content)

    # Missing sidecar
    with pytest.raises(IntegrityError, match="sidecar"):
        reader.read_verified("golden.jsonl")

    # Malformed sidecar (non-64-hex / trailing junk)
    sidecar = tmp_path / "golden.jsonl.sha256"
    sidecar.write_bytes(b"not-a-sha\n")
    with pytest.raises(IntegrityError, match="sha256"):
        reader.read_verified("golden.jsonl")

    # Valid sidecar then tamper 1 byte
    _write_sidecar(dataset, content)
    _write_lf(dataset, content.replace("case-1", "case-2"))
    with pytest.raises(IntegrityError, match="mismatch"):
        reader.read_verified("golden.jsonl")


def test_resolve_safe_path_blocks_traversal_outside_root_and_symlink(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "secret.jsonl"
    _write_lf(outside, _sample_case_json() + "\n")

    with pytest.raises(IntegrityError, match="escapes"):
        resolve_safe_path(root, "../secret.jsonl")

    with pytest.raises(IntegrityError, match="escapes"):
        resolve_safe_path(root, str(outside))

    # Symlink escaping root (Windows may disallow creating symlinks without Developer Mode)
    link = root / "escape.jsonl"
    try:
        link.symlink_to(outside)
    except OSError:
        # Still confirm direct absolute external path is blocked
        with pytest.raises(IntegrityError, match="escapes"):
            resolve_safe_path(root, outside.resolve())
    else:
        with pytest.raises(IntegrityError, match="escapes"):
            resolve_safe_path(root, "escape.jsonl")


def test_reader_enforces_size_cap_utf8_and_forbids_bom(tmp_path: Path) -> None:
    reader = FileSystemArtifactReader(tmp_path, max_bytes=32)
    big = tmp_path / "big.jsonl"
    _write_lf(big, "x" * 64)
    _write_sidecar(big, "x" * 64)
    with pytest.raises(IntegrityError, match="exceeds"):
        reader.read_verified("big.jsonl")

    assert DEFAULT_MAX_ARTIFACT_BYTES == 10 * 1024 * 1024

    with pytest.raises(IntegrityError, match="UTF-8"):
        canonicalize_utf8_lf(b"\xff\xfe\x00")

    with pytest.raises(IntegrityError, match="BOM"):
        canonicalize_utf8_lf(b"\xef\xbb\xbfhello\n")


def test_load_golden_dataset_valid_and_error_cases(tmp_path: Path) -> None:
    reader = FileSystemArtifactReader(tmp_path)
    valid_text = _sample_case_json("c-1") + "\n\n" + _sample_case_json("c-2") + "\n"
    dataset = tmp_path / "golden.jsonl"
    _write_lf(dataset, valid_text)
    expected_sha = _write_sidecar(dataset, valid_text)

    cases, sha = load_golden_dataset(reader, "golden.jsonl")
    assert sha == expected_sha
    assert [c.case_id for c in cases] == ["c-1", "c-2"]
    assert cases[0].expected_schema == (("answer", "str"),)

    # Malformed JSONL reports exact 1-based line number
    bad_line_text = _sample_case_json("c-1") + "\n{broken\n"
    bad_line = tmp_path / "bad_line.jsonl"
    _write_lf(bad_line, bad_line_text)
    _write_sidecar(bad_line, bad_line_text)
    with pytest.raises(IntegrityError, match="line 2"):
        load_golden_dataset(reader, "bad_line.jsonl")

    # Non-RFC 8259 constant rejected
    nan_text = '{"case_id":"c-1","query":"q","extra":NaN}\n'
    nan_file = tmp_path / "nan.jsonl"
    _write_lf(nan_file, nan_text)
    _write_sidecar(nan_file, nan_text)
    with pytest.raises(IntegrityError, match="line 1"):
        load_golden_dataset(reader, "nan.jsonl")

    # Empty dataset rejected
    empty_file = tmp_path / "empty.jsonl"
    _write_lf(empty_file, "\n   \n")
    _write_sidecar(empty_file, "\n   \n")
    with pytest.raises(IntegrityError, match="empty"):
        load_golden_dataset(reader, "empty.jsonl")

    # Duplicate case_id rejected
    dup_text = _sample_case_json("dup") + "\n" + _sample_case_json("dup") + "\n"
    dup_file = tmp_path / "dup.jsonl"
    _write_lf(dup_file, dup_text)
    _write_sidecar(dup_file, dup_text)
    with pytest.raises(IntegrityError, match="duplicate"):
        load_golden_dataset(reader, "dup.jsonl")


def test_load_prompt_manifest_valid_and_invalid(tmp_path: Path) -> None:
    reader = FileSystemArtifactReader(tmp_path)
    manifest_text = _sample_manifest_json() + "\n"
    manifest_path = tmp_path / "manifest.json"
    _write_lf(manifest_path, manifest_text)
    expected_sha = _write_sidecar(manifest_path, manifest_text)

    manifest, sha = load_prompt_manifest(reader, "manifest.json")
    assert isinstance(manifest, PromptManifest)
    assert sha == expected_sha
    assert manifest.prompt_id == "rag-qa"
    assert manifest.temperature == Decimal("0")
    assert manifest.max_output_tokens == 256

    # Missing required field
    bad_manifest = tmp_path / "bad_manifest.json"
    bad_text = json.dumps({"prompt_id": "only"}) + "\n"
    _write_lf(bad_manifest, bad_text)
    _write_sidecar(bad_manifest, bad_text)
    with pytest.raises(IntegrityError, match="missing"):
        load_prompt_manifest(reader, "bad_manifest.json")

    # Non-RFC 8259 constant rejected in manifest
    inf_manifest = tmp_path / "inf_manifest.json"
    inf_text = (
        '{"prompt_id":"p","version":"1","model_id":"m",'
        '"temperature":Infinity,"max_output_tokens":10}\n'
    )
    _write_lf(inf_manifest, inf_text)
    _write_sidecar(inf_manifest, inf_text)
    with pytest.raises(IntegrityError, match="invalid JSON"):
        load_prompt_manifest(reader, "inf_manifest.json")

    # Non-string or blank prompt_id / version / model_id rejected (no str() coercion)
    for bad_fields in (
        {"prompt_id": 123, "version": "1.0.0", "model_id": "stub-v1"},
        {"prompt_id": "rag-qa", "version": "   ", "model_id": "stub-v1"},
        {"prompt_id": "rag-qa", "version": "1.0.0", "model_id": None},
    ):
        bad_payload = {
            **bad_fields,
            "temperature": "0",
            "max_output_tokens": 16,
        }
        bad_path = tmp_path / "bad_str_manifest.json"
        text = json.dumps(bad_payload) + "\n"
        _write_lf(bad_path, text)
        _write_sidecar(bad_path, text)
        with pytest.raises(IntegrityError, match="non-empty string"):
            load_prompt_manifest(reader, "bad_str_manifest.json")


def test_reader_rejects_invalid_max_bytes_empty_and_oversized_sidecar(tmp_path: Path) -> None:
    with pytest.raises(IntegrityError, match="max_bytes"):
        FileSystemArtifactReader(tmp_path, max_bytes=0)

    with pytest.raises(IntegrityError, match="max_bytes"):
        FileSystemArtifactReader(tmp_path, max_bytes=True)

    reader = FileSystemArtifactReader(tmp_path)
    dataset = tmp_path / "sample.jsonl"
    content = _sample_case_json() + "\n"
    _write_lf(dataset, content)
    sidecar = tmp_path / "sample.jsonl.sha256"

    sidecar.write_bytes(b"   \n")
    with pytest.raises(IntegrityError, match="empty"):
        reader.read_verified("sample.jsonl")

    sidecar.write_bytes(b"a" * 64 + b" " + b"x" * 4096)
    with pytest.raises(IntegrityError, match="4096"):
        reader.read_verified("sample.jsonl")
