"""Public errors for unavailable external services."""


class AIServiceUnavailable(RuntimeError):
    """The configured AI provider could not complete the request."""


class LocationRequired(ValueError):
    """A complaint requires a confirmed map location or grounded written address."""


def confirmed_text_location(resolution, text):
    """Accept a citizen-confirmed address grounded in their complaint, without a pin."""
    import unicodedata
    def normalized(value):
        return " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    if not resolution or resolution.get("source") != "confirmed_text":
        return None
    phrases = resolution.get("source_phrases") or []
    generic = {"here", "my house", "my home", "near me", "yahan", "mere ghar", "hamare gaon"}
    if (resolution.get("precision") != "unknown" or not phrases
            or any(not p.strip() or normalized(p) not in normalized(text) for p in phrases)
            or all(normalized(p) in generic for p in phrases)
            or resolution.get("label") != ", ".join(phrases)):
        raise LocationRequired("Confirm a named issue address from your complaint or choose a map pin.")
    return resolution["label"]


def require_location(lat, lng) -> None:
    """Require valid coordinates from a tagged or citizen-confirmed detected place."""
    import math
    try:
        valid = lat is not None and lng is not None and math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180
    except TypeError:
        valid = False
    if not valid:
        raise LocationRequired("Add an issue location: tag a map pin or confirm a place identified from your text or voice before registering the complaint.")
