"""JanSahayak AI FastAPI application."""

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.clusters.router import router as clusters_router
from app.core.config import settings
from app.core.db import get_conn
from app.intake.router import router as intake_router
from app.rootcause.router import router as rootcause_router
from app.routing.router import router as routing_router
from app.verification.router import router as verification_router

app = FastAPI(title="JanSahayak AI", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(intake_router)
app.include_router(routing_router)
app.include_router(clusters_router)
app.include_router(verification_router)
app.include_router(rootcause_router)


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
        raise HTTPException(status_code=503, detail=str(exc)) from exc
