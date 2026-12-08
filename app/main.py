"""JanSahayak AI FastAPI application."""

import logging
import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.clusters.router import router as clusters_router
from app.core.config import settings
from app.core.db import get_conn
from app.core.errors import AIServiceUnavailable, LocationRequired
from app.intake.router import router as intake_router
from app.rootcause.router import router as rootcause_router
from app.routing.router import router as routing_router
from app.verification.router import router as verification_router
from app.intelligence.router import router as intelligence_router

from app.channels.router import router as channels_router
from app.resolution.router import router as resolution_router
from app.oversight.router import router as oversight_router
from app.access.service import authorize_request
from app.access.router import router as access_router


@asynccontextmanager
async def lifespan(app):
    from app.channels.telegram import start_poller
    from app.channels.worker import start_worker
    from app.resolution.worker import start_worker as start_resolution_worker
    from app.oversight.worker import start_worker as start_rca_worker
    handles = [handle for handle in (start_worker(), start_poller(), start_resolution_worker(), start_rca_worker()) if handle]
    try:
        yield
    finally:
        for stop, thread in handles:
            stop.set()
        for stop, thread in handles:
            await asyncio.to_thread(thread.join, 3)


app = FastAPI(title="JanSahayak AI", version="0.1.0", lifespan=lifespan, dependencies=[Depends(authorize_request)])


@app.exception_handler(LocationRequired)
async def location_required(request: Request, exc: LocationRequired) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc), "code": "location_required"})


@app.exception_handler(AIServiceUnavailable)
async def ai_unavailable(request: Request, exc: AIServiceUnavailable) -> JSONResponse:
    """Return an actionable error without exposing provider internals."""
    return JSONResponse(
        status_code=503,
        content={"detail": str(exc)},
        headers={"Retry-After": "10"},
    )


@app.middleware("http")
async def handle_server_errors(request: Request, call_next):
    """Keep unexpected failures readable by the browser and redact internals."""
    try:
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        return response
    except Exception as exc:
        logging.getLogger(__name__).error("Request failed: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={"detail": "The server could not complete this request. Please try again shortly."},
        )


# Register CORS last so it also wraps the error response middleware.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(intake_router)
app.include_router(access_router)
app.include_router(routing_router)
app.include_router(clusters_router)
app.include_router(verification_router)
app.include_router(rootcause_router)
app.include_router(intelligence_router)
app.include_router(channels_router)
app.include_router(resolution_router)
app.include_router(oversight_router)


@app.get("/health")
def health() -> dict[str, str]:
    """Return service status and active LLM provider."""
    return {"status": "ok", "llm_provider": settings.llm_provider}


@app.get("/health/db")
def health_db() -> dict[str, object]:
    """Check database connectivity and installed PostGIS/pgvector extensions."""
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT extname
                    FROM pg_extension
                    WHERE extname IN ('vector', 'postgis')
                    ORDER BY extname
                    """
                )
                rows = cur.fetchall()
        extensions = [row["extname"] for row in rows]
        return {"status": "ok", "extensions": extensions}
    except Exception as exc:
        logging.getLogger(__name__).warning("Database health check failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Database unavailable. Check the backend connection configuration.") from exc
