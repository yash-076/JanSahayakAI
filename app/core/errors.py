"""Public errors for unavailable external services."""


class AIServiceUnavailable(RuntimeError):
    """The configured AI provider could not complete the request."""


class LocationRequired(ValueError):
    """A complaint cannot be registered without an explicit location pin."""


def require_location(lat, lng) -> None:
    """Require valid coordinates from a tagged or citizen-confirmed detected place."""
    import math
    try:
        valid = lat is not None and lng is not None and math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180
    except TypeError:
        valid = False
    if not valid:
        raise LocationRequired("Add an issue location: tag a map pin or confirm a place identified from your text or voice before registering the complaint.")
