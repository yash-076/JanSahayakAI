"""Structured issue extraction from PII-masked complaint text."""

from langchain_core.prompts import ChatPromptTemplate

from app.core.llm import get_structured
from app.intake.schemas import Extraction

SYSTEM_PROMPT = """You are an AI intake assistant for JanSahayak AI, a civic grievance platform for Uttar Pradesh.
You read a citizen complaint written in Hindi (Devanagari), English, or Hinglish. A single complaint may describe multiple distinct civic issues.

Instructions:
1. Split the complaint into separate, distinct issues.
2. Assign ONE category per issue from the fixed enum:
   pothole, road_damage, drain_blockage, garbage, sewage, streetlight, power_fault, water_supply, water_leak, other.
   Use "other" whenever you are unsure.
3. Assign urgency per issue:
   - Safety hazards, exposed live wires, collapsed roads, or no water supply for days = high or critical.
   - Standard civic complaints = normal or low.
4. Extract any location clues into location_text (or null if none are present).
5. Provide a short, factual summary per issue and an honest confidence score (0 to 1).
6. Do NOT invent details that are not in the complaint.
"""

_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", SYSTEM_PROMPT),
        ("human", "{text}"),
    ]
)


def extract(masked_text: str) -> Extraction:
    """Extract structured civic issues from PII-masked complaint text."""
    prompt_value = _PROMPT.invoke({"text": masked_text})
    structured_llm = get_structured(Extraction)
    return structured_llm.invoke(prompt_value)
