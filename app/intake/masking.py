"""PII masking for Hindi (Devanagari), English, and Hinglish citizen complaints."""

import logging
import re

logger = logging.getLogger(__name__)

# Regex patterns ordered from most specific to least specific to avoid partial collisions.
_AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
_PIN_RE = re.compile(r"(?<!\d)[1-9]\d{5}(?!\d)")
_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")

# Hindi, Hinglish, and English name-introduction patterns.
_NAME_PATTERNS = [
    re.compile(r"(?i)\b(?:my name is|i am|this is|name\s*:)\s+(?!(?:in|at|near|from|reporting|calling|facing|having|writing|complaining|living|located|standing)\b)([A-Z][a-z]+(?:\s+(?!(?:from|in|at|near|and|se)\b)[A-Z][a-z]+){0,2})"),
    re.compile(r"(?i)\b(?:mera naam|hamar naam|hamaar naam|hamra naam|hamar naav|hamaar naav|hamar naaw|main|mai)\s+([a-zA-Z]+(?:\s+(?!(?:from|in|at|near|se)\b)[a-zA-Z]+){0,2})(?=\s+(?:bol|hai|hun|hoon|hu|ba|bani|hawe|hawa)\b)"),
    re.compile(r"(?:मेरा नाम|हमार नाम|हमरा नाम|हमर नाम|हमार नांव|हमार नाँव|हमर नाँव|नाम\s*:)\s*([^\s,।.!?]+(?:\s+[^\s,।.!?]+){0,2})(?=\s+(?:बोल|हूँ|हूं|है|बा|बानी|हवे|हई)|[,।.!?]|$)"),
    re.compile(r"मैं\s+([^\s,।.!?]+(?:\s+(?!से(?:\s|$))[^\s,।.!?]+){0,2})(?=\s+(?:हूँ|हूं)(?:\s|[,।.!?]|$))"),
]

_TAG_BY_TYPE = {
    "AADHAAR": "<AADHAAR>",
    "IN_AADHAAR": "<AADHAAR>",
    "PHONE": "<PHONE>",
    "IN_PHONE": "<PHONE>",
    "PHONE_NUMBER": "<PHONE>",
    "PIN": "<PIN>",
    "IN_PIN": "<PIN>",
    "EMAIL": "<EMAIL>",
    "EMAIL_ADDRESS": "<EMAIL>",
    "PERSON": "<PERSON>",
}

_PRESIDIO_LOADED: bool | None = None
_ANALYZER = None
_ANONYMIZER = None


def _init_presidio() -> bool:
    """Lazily initialize Presidio AnalyzerEngine and AnonymizerEngine."""
    global _PRESIDIO_LOADED, _ANALYZER, _ANONYMIZER
    if _PRESIDIO_LOADED is not None:
        return _PRESIDIO_LOADED

    try:
        import spacy.util
        from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        from presidio_anonymizer import AnonymizerEngine

        if spacy.util.is_package("en_core_web_lg"):
            analyzer = AnalyzerEngine()
        elif spacy.util.is_package("en_core_web_sm"):
            provider = NlpEngineProvider(
                nlp_configuration={
                    "nlp_engine_name": "spacy",
                    "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
                }
            )
            analyzer = AnalyzerEngine(nlp_engine=provider.create_engine())
        else:
            raise OSError("No spaCy English model (en_core_web_lg/sm) installed")
        recognizers = [
            PatternRecognizer(
                supported_entity="IN_AADHAAR",
                patterns=[Pattern("aadhaar", _AADHAAR_RE.pattern, 0.85)],
            ),
            PatternRecognizer(
                supported_entity="IN_PHONE",
                patterns=[Pattern("in_phone", _PHONE_RE.pattern, 0.85)],
            ),
            PatternRecognizer(
                supported_entity="IN_PIN",
                patterns=[Pattern("in_pin", _PIN_RE.pattern, 0.75)],
            ),
            PatternRecognizer(
                supported_entity="EMAIL_ADDRESS",
                patterns=[Pattern("email", _EMAIL_RE.pattern, 0.9)],
            ),
        ]
        for rec in recognizers:
            analyzer.registry.add_recognizer(rec)

        _ANALYZER = analyzer
        _ANONYMIZER = AnonymizerEngine()
        _PRESIDIO_LOADED = True
    except Exception as exc:
        logger.warning("Presidio failed to load (%s); falling back to regex PII masking.", exc)
        _PRESIDIO_LOADED = False

    return _PRESIDIO_LOADED


def _mask_with_regex(text: str, findings: list[dict[str, str]]) -> str:
    """Apply deterministic regex masking for Indian PII and Hindi/English/Hinglish names."""
    rules: list[tuple[str, re.Pattern[str], str]] = [
        ("AADHAAR", _AADHAAR_RE, "<AADHAAR>"),
        ("PHONE", _PHONE_RE, "<PHONE>"),
        ("PIN", _PIN_RE, "<PIN>"),
        ("EMAIL", _EMAIL_RE, "<EMAIL>"),
    ]
    masked = text
    for pii_type, pattern, tag in rules:
        if pattern.search(masked):
            masked = pattern.sub(tag, masked)
            findings.append({"type": pii_type})

    for name_re in _NAME_PATTERNS:
        def _replace_name(match: re.Match[str]) -> str:
            findings.append({"type": "PERSON"})
            full = match.group(0)
            name = match.group(1)
            return full.replace(name, "<PERSON>", 1)

        masked = name_re.sub(_replace_name, masked)

    return masked


def mask_pii(text: str) -> tuple[str, list[dict[str, str]]]:
    """Mask PII in Hindi, English, or Hinglish text and return (masked_text, findings)."""
    if not text:
        return text, []

    findings: list[dict[str, str]] = []
    masked = text

    if _init_presidio() and _ANALYZER is not None and _ANONYMIZER is not None:
        from presidio_anonymizer.entities import OperatorConfig

        entities = ["IN_AADHAAR", "IN_PHONE", "IN_PIN", "EMAIL_ADDRESS", "PERSON"]
        results = _ANALYZER.analyze(text=masked, entities=entities, language="en")
        if results:
            operators = {
                ent: OperatorConfig("replace", {"new_value": _TAG_BY_TYPE.get(ent, f"<{ent}>")})
                for ent in entities
            }
            anonymized = _ANONYMIZER.anonymize(
                text=masked, analyzer_results=results, operators=operators
            )
            masked = anonymized.text
            for res in results:
                tag_type = _TAG_BY_TYPE.get(res.entity_type, res.entity_type).strip("<>")
                findings.append({"type": tag_type})

    # Always run regex pass to catch Hindi names and any pattern Presidio missed.
    masked = _mask_with_regex(masked, findings)

    # Deduplicate finding types while preserving order.
    seen: set[str] = set()
    unique_findings: list[dict[str, str]] = []
    for item in findings:
        if item["type"] not in seen:
            seen.add(item["type"])
            unique_findings.append(item)

    return masked, unique_findings
