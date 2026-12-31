"""Offline unit tests for cross-family judge router, ZDR guard, GitHub HMAC, and PR reporter."""

from __future__ import annotations

import hashlib
import hmac
from decimal import Decimal

import httpx
import pytest

from evalgate.infrastructure.github_reporter import (
    GitHubPRReporter,
    format_pr_comment,
    verify_github_signature,
)
from evalgate.infrastructure.judge import (
    CrossFamilyJudgeRouter,
    ExternalProviderBlockedError,
    ExternalProviderPolicy,
    StubJudgeAdapter,
)


def test_cross_family_judge_router_deterministic_first_warning_and_shadow() -> None:
    judge = StubJudgeAdapter(model_family="anthropic", verdict_pass=False, score=Decimal("0.4"))
    router = CrossFamilyJudgeRouter(
        judge=judge,
        candidate_model_family="openai",
        policy=ExternalProviderPolicy(
            app_env="production",
            allow_external_provider=True,
            zdr_confirmed=True,
            max_input_tokens=100,
            max_output_tokens=64,
        ),
    )

    # Deterministic unambiguous result skips the judge completely
    skipped = router.evaluate(
        query="hi",
        output_text="ok",
        deterministic_passed=True,
        ambiguous=False,
        input_tokens=20,
        output_tokens=10,
    )
    assert skipped.judge_invoked is False
    assert skipped.final_passed is True
    assert judge.call_count == 0

    # Ambiguous cross-family invokes judge and applies verdict
    judged = router.evaluate(
        query="hi",
        output_text="ok",
        deterministic_passed=True,
        ambiguous=True,
        input_tokens=20,
        output_tokens=10,
    )
    assert judged.judge_invoked is True
    assert judged.same_family_warning is False
    assert judged.final_passed is False
    assert judge.call_count == 1

    # Same-family sets same_family_warning=True; shadow mode keeps deterministic decision
    same_judge = StubJudgeAdapter(model_family="openai", verdict_pass=False, score=Decimal("0.2"))
    shadow_router = CrossFamilyJudgeRouter(
        judge=same_judge,
        candidate_model_family="openai",
        shadow_mode=True,
        policy=ExternalProviderPolicy(app_env="local"),
    )
    shadow_res = shadow_router.evaluate(
        query="hi",
        output_text="ok",
        deterministic_passed=True,
        ambiguous=True,
        input_tokens=20,
        output_tokens=10,
    )
    assert shadow_res.judge_invoked is True
    assert shadow_res.same_family_warning is True
    assert shadow_res.shadow_disagreement is True
    assert shadow_res.final_passed is True


def test_external_provider_policy_q3_5_fail_closed_and_token_caps() -> None:
    judge = StubJudgeAdapter(model_family="anthropic", is_external=True)

    # Missing allow_external_provider
    with pytest.raises(ExternalProviderBlockedError):
        CrossFamilyJudgeRouter(
            judge=judge,
            candidate_model_family="openai",
            policy=ExternalProviderPolicy(
                app_env="production",
                allow_external_provider=False,
                zdr_confirmed=True,
            ),
        ).evaluate(
            query="q",
            output_text="a",
            deterministic_passed=True,
            ambiguous=True,
            input_tokens=10,
            output_tokens=5,
        )

    # Missing zdr_confirmed
    with pytest.raises(ExternalProviderBlockedError):
        CrossFamilyJudgeRouter(
            judge=judge,
            candidate_model_family="openai",
            policy=ExternalProviderPolicy(
                app_env="production",
                allow_external_provider=True,
                zdr_confirmed=False,
            ),
        ).evaluate(
            query="q",
            output_text="a",
            deterministic_passed=True,
            ambiguous=True,
            input_tokens=10,
            output_tokens=5,
        )

    # Token cap violation raises ValueError
    with pytest.raises(ValueError, match="max_input_tokens"):
        CrossFamilyJudgeRouter(
            judge=judge,
            candidate_model_family="openai",
            policy=ExternalProviderPolicy(app_env="local", max_input_tokens=10),
        ).evaluate(
            query="q",
            output_text="a",
            deterministic_passed=True,
            ambiguous=True,
            input_tokens=11,
            output_tokens=5,
        )


def test_github_signature_verification_and_comment_formatter() -> None:
    body = b'{"action":"opened"}'
    secret = "test-webhook-secret"
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    good_sig = f"sha256={digest}"

    assert verify_github_signature(body, good_sig, secret) is True
    assert verify_github_signature(body + b"x", good_sig, secret) is False
    assert verify_github_signature(body, f"sha1={digest}", secret) is False
    assert verify_github_signature(body, good_sig, "") is False
    assert verify_github_signature(body, None, secret) is False

    comment = format_pr_comment(
        status="BLOCK",
        baseline_run_id="base",
        candidate_run_id="cand",
        cost_delta_usd_per_task="0.000500",
        latency_p95_delta_ms="12.500000",
        note="noise_floor checked",
    )
    assert "BLOCK" in comment
    assert "0.000500" in comment
    assert "12.500000" in comment
    assert "base" in comment and "cand" in comment


async def test_github_pr_reporter_posts_comment_via_httpx() -> None:
    captured: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(201, json={"id": 99})

    transport = httpx.MockTransport(_handler)
    reporter = GitHubPRReporter(token="gh-stub-token", transport=transport)
    status = await reporter.post_pr_comment(
        repo_full_name="samucabsb/evalgate",
        pr_number=42,
        body="EvalGate PASS",
    )
    assert status == 201
    assert len(captured) == 1
    assert str(captured[0].url).endswith("/repos/samucabsb/evalgate/issues/42/comments")
    assert captured[0].headers["authorization"] == "Bearer gh-stub-token"
