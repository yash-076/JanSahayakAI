"""Pydantic v2 schemas for grievance intake and AI extraction."""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class Category(str, Enum):
    """Fixed civic issue categories."""

    pothole = "pothole"
    road_damage = "road_damage"
    drain_blockage = "drain_blockage"
    garbage = "garbage"
    sewage = "sewage"
    streetlight = "streetlight"
    power_fault = "power_fault"
    water_supply = "water_supply"
    water_leak = "water_leak"
    other = "other"


class Urgency(str, Enum):
    """Urgency levels for extracted issues."""

    low = "low"
    normal = "normal"
    high = "high"
    critical = "critical"


class Issue(BaseModel):
    """Single civic issue extracted from a citizen complaint."""

    category: Category
    sub_type: str
    urgency: Urgency
    summary: str
    confidence: float = Field(ge=0.0, le=1.0)


class Extraction(BaseModel):
    """Structured extraction output for a citizen complaint."""

    issues: list[Issue] = Field(min_length=1)
    location_text: str | None = None
    language: Literal["hi", "en", "hinglish", "other"]
    overall_confidence: float = Field(ge=0.0, le=1.0)


REQUIRED_DETAILS = ("category", "location", "urgency_detail")
MissingField = Literal["category", "location", "urgency_detail"]


class FollowUp(BaseModel):
    """Follow-up completeness check and single next question for conversational intake."""

    complete: bool
    missing_fields: list[MissingField] = Field(default_factory=list)
    next_question: str | None = None
    language: Literal["hi", "en", "hinglish"]
