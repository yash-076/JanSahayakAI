"""Multimodal vision assessment of before/after repair photos."""

import base64

from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from app.core.llm import get_structured


class VisionResult(BaseModel):
    """Structured multimodal assessment of repair evidence."""

    issue_resolved: bool
    matches_complaint: bool
    same_scene_plausible: bool
    confidence: float = Field(ge=0.0, le=1.0)
    notes: str


def _to_data_url(image_bytes: bytes) -> str:
    """Encode image bytes as a base64 JPEG/PNG data URL."""
    mime = "image/png" if image_bytes.startswith(b"\x89PNG") else "image/jpeg"
    b64 = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{mime};base64,{b64}"


def assess(
    complaint_summary: str,
    before_image_bytes: bytes | None,
    after_image_bytes: bytes,
) -> VisionResult:
    """Assess whether the after-photo shows the complained issue is resolved."""
    content: list[dict] = [
        {
            "type": "text",
            "text": (
                "You are a civic repair verification assistant. "
                "Compare the complaint summary and photos. "
                "Never declare fraud; report factual visual consistency.\n"
                f"Complaint summary: {complaint_summary}"
            ),
        }
    ]
    if before_image_bytes:
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": _to_data_url(before_image_bytes)},
            }
        )
    content.append(
        {
            "type": "image_url",
            "image_url": {"url": _to_data_url(after_image_bytes)},
        }
    )

    msg = HumanMessage(content=content)
    return get_structured(VisionResult).invoke([msg])
