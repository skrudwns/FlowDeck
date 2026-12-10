"""uv run uvicorn flowdeck.api.app:app --reload  →  http://localhost:8000/docs"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from flowdeck.api.deps import SessionDep
from flowdeck.api.routes import audit, jobs, products, runs, snapshots, trust
from flowdeck.control import ControlError


def create_app() -> FastAPI:
    app = FastAPI(
        title="FlowDeck API",
        version="0.1.0",
        description=(
            "수집 대상, 가격 이력, 수집 실행 이력 조회와 수동 실행·주기·대상 관리, "
            "신뢰도(근거 카드, 대장, 실제 성적)"
        ),
    )

    @app.exception_handler(ControlError)
    def control_error(_request: Request, e: ControlError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=e.status)

    @app.get("/health", tags=["health"])
    def health(session: SessionDep) -> dict[str, str]:
        session.execute(text("select 1"))
        return {"status": "ok"}

    app.include_router(jobs.router)
    app.include_router(products.router)
    app.include_router(snapshots.router)
    app.include_router(runs.router)
    app.include_router(audit.router)
    app.include_router(trust.router)
    return app


app = create_app()
