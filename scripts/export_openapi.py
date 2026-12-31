"""Export the canonical EvalGate OpenAPI schema to contracts/openapi.json (LF, sorted)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from evalgate.api import ApiSettings, create_app


def _dummy_factory() -> async_sessionmaker[AsyncSession]:
    async def _never() -> None:
        raise RuntimeError("unused during OpenAPI export")

    return cast(async_sessionmaker[AsyncSession], _never)


def main() -> None:
    app = create_app(
        session_factory=_dummy_factory(),
        settings=ApiSettings(app_env="local", commit_sha="dev"),
    )
    out = Path(__file__).resolve().parent.parent / "contracts" / "openapi.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"
    out.write_text(rendered, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
