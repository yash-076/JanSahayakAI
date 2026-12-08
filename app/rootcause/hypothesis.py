"""AI-drafted root-cause hypothesis for municipal engineers (advisory only)."""

from typing import Any

from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.core.llm import get_structured


class RootCauseHypothesis(BaseModel):
    """Structured advisory hypothesis for a recurring civic issue."""

    probable_cause: str
    recommendation: str
    confidence: float = Field(ge=0.0, le=1.0)
    caveats: str


_SYSTEM_PROMPT = """You are drafting a root-cause hypothesis for a municipal engineer, NOT stating an established fact.
Use ONLY the provided masked complaint summaries and repair history.
Do not invent infrastructure details not in the data.
Recommend an engineering investigation or permanent-fix review.
Explicitly state caveats when data is limited or inconclusive.
"""

_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", _SYSTEM_PROMPT),
        (
            "human",
            "Asset: {asset_ref}\nCategory: {category}\n"
            "Repair history: {repair_history}\n"
            "Complaint summaries (masked): {summaries}",
        ),
    ]
)


def draft(
    asset_ref: str,
    category: str,
    masked_summaries: list[str],
    repair_history: list[dict[str, Any]],
) -> RootCauseHypothesis:
    """Draft an advisory RootCauseHypothesis from masked summaries and repair history."""
    prompt_val = _PROMPT.invoke(
        {
            "asset_ref": asset_ref,
            "category": category,
            "repair_history": str(repair_history),
            "summaries": "; ".join(masked_summaries),
        }
    )
    return get_structured(RootCauseHypothesis).invoke(prompt_val)
