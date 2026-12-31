"""Cross-family judge adapters, deterministic-first routing, shadow mode, and Q3-5 ZDR guard."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from evalgate.domain.models import require_finite_decimal
from evalgate.infrastructure.observability import get_tracer

logger = logging.getLogger("evalgate.judge")


class ExternalProviderBlockedError(PermissionError):
    """Raised when an external LLM provider/judge is called without consent + ZDR (Q3-5)."""


@dataclass(frozen=True, slots=True)
class ExternalProviderPolicy:
    """Fail-closed policy governing external provider/judge calls and token caps."""

    app_env: str = "production"
    allow_external_provider: bool = False
    zdr_confirmed: bool = False
    max_input_tokens: int = 8192
    max_output_tokens: int = 1024

    def check_allowed(self, *, is_external: bool, input_tokens: int, output_tokens: int) -> None:
        if input_tokens < 0 or input_tokens > self.max_input_tokens:
            raise ValueError(f"input_tokens {input_tokens} exceeds max_input_tokens")
        if output_tokens < 0 or output_tokens > self.max_output_tokens:
            raise ValueError(f"output_tokens {output_tokens} exceeds max_output_tokens")
        if (
            is_external
            and self.app_env != "local"
            and not (self.allow_external_provider and self.zdr_confirmed)
        ):
            raise ExternalProviderBlockedError(
                "external provider blocked: set EVALGATE_ALLOW_EXTERNAL_PROVIDER=1 "
                "and zdr_confirmed=True"
            )


@dataclass(frozen=True, slots=True)
class JudgeVerdict:
    """Single judge evaluation output."""

    passed: bool
    score: Decimal
    model_family: str
    reason: str = ""


@dataclass(frozen=True, slots=True)
class RoutedJudgeDecision:
    """Combined deterministic-first and cross-family judge outcome."""

    final_passed: bool
    judge_invoked: bool
    same_family_warning: bool
    shadow_disagreement: bool
    verdict: JudgeVerdict | None


class JudgePort(Protocol):
    @property
    def model_family(self) -> str: ...

    @property
    def is_external(self) -> bool: ...

    def judge(self, *, query: str, output_text: str) -> JudgeVerdict: ...


class StubJudgeAdapter:
    """Deterministic zero-cost judge adapter for CI and offline testing."""

    def __init__(
        self,
        *,
        model_family: str,
        verdict_pass: bool = True,
        score: Decimal = Decimal("1.0"),
        is_external: bool = False,
    ) -> None:
        self._model_family = model_family
        self._verdict_pass = verdict_pass
        self._score = require_finite_decimal(score, "score")
        self._is_external = is_external
        self.call_count = 0

    @property
    def model_family(self) -> str:
        return self._model_family

    @property
    def is_external(self) -> bool:
        return self._is_external

    def judge(self, *, query: str, output_text: str) -> JudgeVerdict:
        del query, output_text
        self.call_count += 1
        return JudgeVerdict(
            passed=self._verdict_pass,
            score=self._score,
            model_family=self._model_family,
            reason="stub verdict",
        )


class CrossFamilyJudgeRouter:
    """Deterministic-first router enforcing cross-family checks, shadow mode, and ZDR guard."""

    def __init__(
        self,
        *,
        judge: JudgePort,
        candidate_model_family: str,
        policy: ExternalProviderPolicy | None = None,
        shadow_mode: bool = False,
    ) -> None:
        self._judge = judge
        self._candidate_family = candidate_model_family.strip().lower()
        self._policy = policy or ExternalProviderPolicy()
        self._shadow_mode = shadow_mode

    def evaluate(
        self,
        *,
        query: str,
        output_text: str,
        deterministic_passed: bool,
        ambiguous: bool,
        input_tokens: int,
        output_tokens: int,
    ) -> RoutedJudgeDecision:
        if not ambiguous:
            return RoutedJudgeDecision(
                final_passed=deterministic_passed,
                judge_invoked=False,
                same_family_warning=False,
                shadow_disagreement=False,
                verdict=None,
            )

        self._policy.check_allowed(
            is_external=self._judge.is_external,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
        with get_tracer("evalgate.judge").start_as_current_span("judge.evaluate") as span:
            span.set_attribute("evalgate.judge.external", self._judge.is_external)
            span.set_attribute("evalgate.judge.shadow", self._shadow_mode)
            verdict = self._judge.judge(query=query, output_text=output_text)
            same_family = verdict.model_family.strip().lower() == self._candidate_family
            span.set_attribute("evalgate.judge.same_family", same_family)
        if same_family:
            logger.warning("same_family_judge_warning family=%s", self._candidate_family)
        disagreement = verdict.passed != deterministic_passed
        if self._shadow_mode:
            if disagreement:
                logger.info(
                    "shadow_judge_disagreement deterministic=%s judge=%s",
                    deterministic_passed,
                    verdict.passed,
                )
            return RoutedJudgeDecision(
                final_passed=deterministic_passed,
                judge_invoked=True,
                same_family_warning=same_family,
                shadow_disagreement=disagreement,
                verdict=verdict,
            )
        return RoutedJudgeDecision(
            final_passed=deterministic_passed and verdict.passed,
            judge_invoked=True,
            same_family_warning=same_family,
            shadow_disagreement=disagreement,
            verdict=verdict,
        )
