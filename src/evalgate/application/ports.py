"""Application-layer ports and transport-neutral contracts (no infrastructure imports)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from evalgate.domain.models import EvalCase, TokenUsage


@dataclass(frozen=True, slots=True)
class ProviderResponse:
    """Deterministic or external provider response for a single case execution."""

    output_text: str
    retrieved_doc_ids: tuple[str, ...]
    citations: tuple[str, ...]
    usage: TokenUsage
    latency_ms: Decimal
    ttft_ms: Decimal
    succeeded: bool


@dataclass(frozen=True, slots=True)
class VerifiedArtifact:
    """UTF-8/LF canonical artifact content paired with its verified SHA-256 digest."""

    path: str
    sha256: str
    content: str


class ProviderPort(Protocol):
    """Port implemented by evaluation model providers (stub in Phase 1)."""

    def evaluate(self, case: EvalCase, *, seed: int, repeat_index: int) -> ProviderResponse:
        """Execute a single case deterministically for the given seed and repeat index."""
        ...


class ArtifactReaderPort(Protocol):
    """Port implemented by integrity-verifying artifact readers."""

    def read_verified(self, relative_path: str) -> VerifiedArtifact:
        """Read and cryptographically verify an artifact against its .sha256 sidecar."""
        ...
