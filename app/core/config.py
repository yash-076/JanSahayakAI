"""Application configuration loaded from environment variables."""

import json
import os
from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv()

ESCALATION_LABELS: dict[int, str] = {
    0: "Officer",
    1: "Department head",
    2: "District admin",
    3: "Field audit",
}


def _json_env(name: str, default: dict) -> dict:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    return json.loads(raw)


class Settings(BaseModel):
    """Runtime settings for JanSahayak AI."""

    llm_provider: str = os.getenv("LLM_PROVIDER", "mock").lower()
    stt_provider: str = os.getenv("STT_PROVIDER", "mock").lower()
    google_api_key: str = os.getenv("GOOGLE_API_KEY", "")
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    gemini_embedding_model: str = os.getenv(
        "GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001"
    )
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o")
    database_url: str = os.getenv("DATABASE_URL", "")
    review_threshold: float = float(os.getenv("REVIEW_THRESHOLD", "0.6"))
    max_followup_turns: int = int(os.getenv("MAX_FOLLOWUP_TURNS", "3"))
    stt_review_threshold: float = float(os.getenv("STT_REVIEW_THRESHOLD", "0.5"))
    stt_max_bytes: int = int(os.getenv("STT_MAX_BYTES", str(10 * 1024 * 1024)))
    cors_origins: str = os.getenv("CORS_ORIGINS", "http://localhost:5173")

    embeddings_mode: str = os.getenv("EMBEDDINGS", "gemini").lower()
    cluster_window_days: int = int(os.getenv("CLUSTER_WINDOW_DAYS", "14"))
    cluster_radius_m: float = float(os.getenv("CLUSTER_RADIUS_M", "500"))
    cluster_max_distance: float = float(os.getenv("CLUSTER_MAX_DISTANCE", "0.35"))
    verify_radius_m: float = float(os.getenv("VERIFY_RADIUS_M", "100"))
    max_upload_bytes: int = int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))
    uploads_dir: str = os.getenv("UPLOADS_DIR", "uploads")
    rc_radius_m: float = float(os.getenv("RC_RADIUS_M", "150"))
    rc_window_days: int = int(os.getenv("RC_WINDOW_DAYS", "45"))
    rc_weights: dict[str, float] = Field(
        default_factory=lambda: _json_env(
            "RC_WEIGHTS",
            {
                "repeat_repairs": 3.0,
                "unique_complaints": 1.0,
                "citizens_affected": 1.5,
                "max_urgency": 1.0,
            },
        )
    )

    severity_weights: dict[str, float] = Field(
        default_factory=lambda: _json_env(
            "SEVERITY_WEIGHTS",
            {"low": 1.0, "normal": 2.0, "high": 4.0, "critical": 8.0},
        )
    )
    cluster_bonus_per_item: float = float(os.getenv("CLUSTER_BONUS_PER_ITEM", "0.5"))
    cluster_bonus_cap: int = int(os.getenv("CLUSTER_BONUS_CAP", "10"))
    age_bonus_per_day: float = float(os.getenv("AGE_BONUS_PER_DAY", "0.3"))
    age_bonus_cap_days: int = int(os.getenv("AGE_BONUS_CAP_DAYS", "14"))
    recurrence_bonus: float = float(os.getenv("RECURRENCE_BONUS", "3.0"))
    sla_hours: dict[str, int] = Field(
        default_factory=lambda: _json_env(
            "SLA_HOURS",
            {"critical": 24, "high": 72, "normal": 168, "low": 336},
        )
    )
    overdue_step_bonuses: dict[int, float] = Field(
        default_factory=lambda: {
            int(k): float(v)
            for k, v in _json_env(
                "OVERDUE_STEP_BONUSES", {"1": 5.0, "2": 8.0, "3": 12.0}
            ).items()
        }
    )

    @property
    def cors_origin_list(self) -> list[str]:
        """Return parsed list of allowed CORS origins."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
