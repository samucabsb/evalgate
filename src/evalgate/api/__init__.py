"""FastAPI application factory with RFC 9457 error handling."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from evalgate.api.auth import InMemoryRateLimiter
from evalgate.api.deps import ApiProblem, ApiSettings, problem_response
from evalgate.api.routes_auth import router as auth_router
from evalgate.api.routes_orgs import router as orgs_router


def create_app(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: ApiSettings | None = None,
) -> FastAPI:
    """Create a configured EvalGate FastAPI application instance."""
    cfg = settings or ApiSettings()
    is_local = cfg.app_env == "local"
    app = FastAPI(
        title="EvalGate API",
        docs_url="/docs" if is_local else None,
        redoc_url="/redoc" if is_local else None,
        openapi_url="/openapi.json" if is_local else None,
    )
    app.state.settings = cfg
    app.state.session_factory = session_factory
    app.state.rate_limiter = InMemoryRateLimiter()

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

    @app.exception_handler(HTTPException)
    async def _http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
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

    @app.get("/health/live")
    async def health_live() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth_router)
    app.include_router(orgs_router)
    return app


__all__ = ["ApiSettings", "create_app"]
