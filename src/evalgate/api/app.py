"""FastAPI application factory with middleware, RFC 9457 errors, and lifespan wiring."""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from evalgate.api.deps import ApiProblem, ApiSettings, problem_response
from evalgate.api.routes_auth import router as auth_router
from evalgate.api.routes_evals import router as evals_router
from evalgate.api.routes_orgs import router as orgs_router
from evalgate.api.routes_traces import router as traces_router
from evalgate.api.routes_webhooks import router as webhooks_router
from evalgate.infrastructure.db.session import (
    check_database_ready,
    create_async_db_engine,
    create_session_factory,
)
from evalgate.infrastructure.observability import EvalGateMetrics, configure_telemetry
from evalgate.infrastructure.outbox import OutboxRepository
from evalgate.infrastructure.redis_limiter import DistributedRateLimiter, RedisEvalClient

logger = logging.getLogger("evalgate.api")
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})
_GUARDED_WRITE_PATHS = frozenset({"/v1/datasets", "/v1/runs", "/v1/compare"})


class PreBodyGuardMiddleware:
    """Pure ASGI guard capping body size (Content-Length + streaming) and write concurrency."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        semaphore: asyncio.BoundedSemaphore,
        max_body_bytes: int,
    ) -> None:
        self._app = app
        self._semaphore = semaphore
        self._max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        method = str(scope.get("method", ""))
        path = str(scope.get("path", "/"))
        if method not in _BODY_METHODS:
            await self._app(scope, receive, send)
            return

        for key, value in scope.get("headers", ()):
            if key.lower() == b"content-length":
                try:
                    length = int(value.decode("ascii"))
                except ValueError:
                    resp = problem_response(
                        status=400,
                        title="Bad Request",
                        detail="Invalid Content-Length header.",
                        instance=path,
                    )
                    await resp(scope, receive, send)
                    return
                if length < 0 or length > self._max_body_bytes:
                    resp = problem_response(
                        status=413,
                        title="Payload Too Large",
                        detail=f"Request body exceeds {self._max_body_bytes} bytes.",
                        instance=path,
                    )
                    await resp(scope, receive, send)
                    return
                break

        received = 0
        exceeded = False
        sent_413 = False

        async def _guarded_receive() -> dict[str, Any]:
            nonlocal received, exceeded
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body", b""))
                if received > self._max_body_bytes:
                    exceeded = True
                    return {"type": "http.request", "body": b"", "more_body": False}
            return dict(message)

        async def _guarded_send(message: Any) -> None:
            nonlocal sent_413
            if exceeded:
                if not sent_413:
                    sent_413 = True
                    resp = problem_response(
                        status=413,
                        title="Payload Too Large",
                        detail=f"Request body exceeds {self._max_body_bytes} bytes.",
                        instance=path,
                    )
                    await resp(scope, receive, send)
                return
            await send(message)

        async def _run() -> None:
            await self._app(scope, _guarded_receive, _guarded_send)
            if exceeded and not sent_413:
                resp = problem_response(
                    status=413,
                    title="Payload Too Large",
                    detail=f"Request body exceeds {self._max_body_bytes} bytes.",
                    instance=path,
                )
                await resp(scope, receive, send)

        if method == "POST" and path in _GUARDED_WRITE_PATHS:
            if self._semaphore.locked():
                resp = problem_response(
                    status=503,
                    title="Service Unavailable",
                    detail="Server write capacity saturated. Retry shortly.",
                    instance=path,
                    headers={"Retry-After": "5"},
                )
                await resp(scope, receive, send)
                return
            async with self._semaphore:
                await _run()
            return

        await _run()


def create_app(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: ApiSettings | None = None,
    readiness_check: Callable[[], Awaitable[bool]] | None = None,
    lifespan: Callable[[FastAPI], Any] | None = None,
    redis_client: RedisEvalClient | None = None,
    set_global_telemetry: bool = False,
) -> FastAPI:
    """Create a configured EvalGate FastAPI application instance."""
    cfg = settings or ApiSettings()
    is_local = cfg.app_env == "local"
    app = FastAPI(
        title="EvalGate API",
        version="1.1.1",
        docs_url="/docs" if is_local else None,
        redoc_url="/redoc" if is_local else None,
        openapi_url="/openapi.json" if is_local else None,
        lifespan=lifespan,
    )
    write_sem = asyncio.BoundedSemaphore(cfg.max_concurrent_writes)
    metrics = EvalGateMetrics()
    telemetry = configure_telemetry(
        otlp_endpoint=cfg.otlp_endpoint,
        service_name="evalgate-api",
        set_global=set_global_telemetry,
    )
    app.state.settings = cfg
    app.state.session_factory = session_factory
    app.state.rate_limiter = DistributedRateLimiter(redis_client=redis_client)
    app.state.write_semaphore = write_sem
    app.state.readiness_check = readiness_check
    app.state.metrics = metrics
    app.state.telemetry = telemetry

    app.add_middleware(
        PreBodyGuardMiddleware,
        semaphore=write_sem,
        max_body_bytes=cfg.max_body_bytes,
    )

    @app.middleware("http")
    async def _observability_and_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        start = time.perf_counter()
        with telemetry.tracer("evalgate.api").start_as_current_span("http.request") as span:
            span.set_attribute("http.request.method", request.method)
            response = await call_next(request)
            route_obj = request.scope.get("route")
            route_label = getattr(route_obj, "path", None) or "__unmatched__"
            span.set_attribute("http.route", route_label)
            span.set_attribute("http.response.status_code", response.status_code)
            metrics.record_http_request(
                method=request.method,
                route=route_label,
                status_code=response.status_code,
                duration_s=time.perf_counter() - start,
            )
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if not is_local:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
            )
        return response

    if cfg.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(cfg.cors_origins),
            allow_credentials=True,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )

    @app.exception_handler(ApiProblem)
    async def _api_problem_handler(request: Request, exc: ApiProblem) -> JSONResponse:
        return problem_response(
            status=exc.status,
            title=exc.title,
            detail=exc.detail,
            instance=request.url.path,
            problem_type=exc.problem_type,
            headers=exc.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return problem_response(
            status=exc.status_code,
            title="HTTP Error",
            detail=str(exc.detail),
            instance=request.url.path,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, _exc: RequestValidationError) -> JSONResponse:
        return problem_response(
            status=422,
            title="Validation Error",
            detail="Request payload failed schema validation.",
            instance=request.url.path,
        )

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled_error type=%s path=%s", type(exc).__name__, request.url.path)
        return problem_response(
            status=500,
            title="Internal Server Error",
            detail="An unexpected error occurred.",
            instance=request.url.path,
        )

    @app.get("/health/live", tags=["ops"])
    async def health_live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["ops"])
    async def health_ready(request: Request) -> JSONResponse:
        checker = request.app.state.readiness_check
        ready = False if checker is None else await checker()
        if not ready:
            return problem_response(
                status=503,
                title="Service Unavailable",
                detail="Database readiness check failed.",
                instance=request.url.path,
            )
        return JSONResponse(status_code=200, content={"status": "ready"})

    @app.get("/status", tags=["ops"])
    async def status() -> dict[str, str]:
        return {"status": "ok", "env": cfg.app_env, "commit_sha": cfg.commit_sha}

    @app.get("/metrics", tags=["ops"])
    async def prometheus_metrics(request: Request) -> Response:
        if not is_local and not cfg.metrics_token:
            return problem_response(
                status=404,
                title="Not Found",
                detail="Metrics endpoint disabled.",
                instance=request.url.path,
            )
        if cfg.metrics_token:
            auth_hdr = request.headers.get("authorization", "")
            parts = auth_hdr.split(" ", maxsplit=1)
            if (
                len(parts) != 2
                or parts[0].lower() != "bearer"
                or not hmac.compare_digest(parts[1].strip(), cfg.metrics_token)
            ):
                return problem_response(
                    status=401,
                    title="Unauthorized",
                    detail="Invalid metrics bearer token.",
                    instance=request.url.path,
                )
        try:
            async with asyncio.timeout(2.0), session_factory() as session:
                pending = await OutboxRepository(session).count_pending_jobs()
                metrics.set_outbox_pending(pending)
        except (TimeoutError, SQLAlchemyError, OSError, RuntimeError, AttributeError) as exc:
            logger.warning("metrics_outbox_pending_refresh_failed type=%s", type(exc).__name__)
        body, content_type = metrics.render()
        return Response(
            content=body,
            media_type=content_type,
            headers={"Cache-Control": "no-store"},
        )

    app.include_router(auth_router)
    app.include_router(orgs_router)
    app.include_router(evals_router)
    app.include_router(traces_router)
    app.include_router(webhooks_router)
    return app


def create_runtime_app() -> FastAPI:
    """Build the production ASGI app reading settings and DB URL from env vars."""
    database_url = os.environ["EVALGATE_DATABASE_URL"]
    redis_url = os.getenv("EVALGATE_REDIS_URL")
    raw_origins = os.getenv("CORS_ORIGINS", "")
    origins = tuple(o.strip() for o in raw_origins.split(",") if o.strip())
    settings = ApiSettings(
        app_env=os.getenv("APP_ENV", "production"),
        commit_sha=os.getenv("COMMIT_SHA", "dev"),
        cors_origins=origins,
        github_webhook_secret=os.getenv("GITHUB_WEBHOOK_SECRET", ""),
        allow_external_provider=os.getenv("EVALGATE_ALLOW_EXTERNAL_PROVIDER") == "1",
        metrics_token=os.getenv("EVALGATE_METRICS_TOKEN", ""),
        otlp_endpoint=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", ""),
        trusted_proxy_hops=int(os.getenv("EVALGATE_TRUSTED_PROXY_HOPS", "0")),
    )
    engine = create_async_db_engine(database_url)
    redis_client = (
        Redis.from_url(redis_url, decode_responses=True, socket_timeout=2.0) if redis_url else None
    )

    @asynccontextmanager
    async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            app.state.telemetry.force_flush()
            if redis_client is not None:
                await redis_client.aclose()
            await engine.dispose()

    async def _ready() -> bool:
        return await check_database_ready(engine)

    return create_app(
        session_factory=create_session_factory(engine),
        settings=settings,
        readiness_check=_ready,
        lifespan=_lifespan,
        redis_client=redis_client,
        set_global_telemetry=True,
    )
