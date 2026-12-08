"""Follow-up completeness analyzer for conversational grievance intake."""

from langchain_core.prompts import ChatPromptTemplate

from app.core.llm import get_structured
from app.intake.schemas import FollowUp

FOLLOWUP_SYSTEM_PROMPT = """You are a helpful assistant at a civic helpline for Uttar Pradesh.
Decide whether the citizen's complaint has all required details:
- category: what is the civic problem
- location: a confirmed issue-location map pin (lat_present=true). Written/spoken place names must be resolved and confirmed or tagged before registration.
- urgency_detail: since when, how serious, or whether anyone is at risk
Everything else is optional.

Rules:
1. If lat_present is true (the browser already provided a map pin), treat location as present.
2. If any required detail is missing, set complete=false, list missing_fields, and ask EXACTLY ONE short, polite question about the most important missing detail.
3. Match the citizen's language (hi, en, awadhi, bhojpuri, or hinglish) using simple words and no jargon. Honor a selected dialect where provided; respond in simple Bhojpuri for Bhojpuri input without changing place names or inventing details.
4. If the citizen said they do not know or want to skip a field (e.g. "pata nahi", "skip", "don't know"), stop asking about that field EXCEPT location. A location pin is mandatory and cannot be skipped.
5. NEVER ask for personal details such as name, phone number, or Aadhaar.
6. NEVER invent facts not stated by the citizen.
"""

_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", FOLLOWUP_SYSTEM_PROMPT),
        ("human", "lat_present={lat_present}\nSelected language/dialect: {dialect}\n\nComplaint so far:\n{text}"),
    ]
)


def analyze(accumulated_masked_text: str, lat_present: bool, dialect: str | None = None) -> FollowUp:
    """Analyze masked conversation text and return FollowUp completeness and next question."""
    prompt_value = _PROMPT.invoke(
        {"text": accumulated_masked_text, "lat_present": str(lat_present).lower(), "dialect": dialect or "detect from the message"}
    )
    return get_structured(FollowUp).invoke(prompt_value)
