"""Ground location mentions in complaint text, then resolve them with map data."""

from collections import OrderedDict
from threading import Lock
import time
import unicodedata
import re

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from typing import Literal

from app.core.config import settings
from app.core.llm import get_structured
from app.intake.masking import mask_pii


class LocationMention(BaseModel):
    source_phrases: list[str] = Field(default_factory=list, max_length=6)
    search_query: str | None = Field(default=None, max_length=300)
    explicit_city: bool = False
    multiple_issue_locations: bool = False
    precision: Literal["landmark", "street", "area", "city", "district", "unknown"] = "unknown"


_lock = Lock()
_last_request = 0.0
_cache: OrderedDict = OrderedDict()


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def coarse_query(query: str) -> str:
    """Keep the named locality; map indexes often lack lettered blocks/sectors."""
    query = re.sub(r"\b(?:[a-z]|\d{1,3}[a-z]?)\s*[-, ]*\s*block\b", " ", query, flags=re.I)
    query = re.sub(r"\b(?:block|sector)\s*[-, ]*\s*(?:[a-z]|\d{1,3}[a-z]?)\b", " ", query, flags=re.I)
    return " ".join(query.split()).strip(" ,")


def compact(text: str) -> str:
    return "".join(c for c in normalize(text) if unicodedata.category(c)[0] in {"L", "M", "N"})


def relevant(query: str, props: dict) -> bool:
    """Reject fuzzy results that share scattered words but not the named locality."""
    local = query
    for key in ("city", "county", "state", "country"):
        value = props.get(key)
        if value:
            local = re.sub(re.escape(str(value)) + r"(?:\s+(?:Nagar|District))?", " ", local, flags=re.I)
    local = re.sub(r"\b(?:near|nearby|opposite|beside|at|in|india)\b", " ", local, flags=re.I)
    anchor = compact(local)
    if not anchor:
        return compact(str(props.get("name", ""))) in {compact(query), compact(str(props.get("city", "")))} and props.get("type", props.get("osm_value")) in {"city", "town", "county", "state"}
    address = " ".join(str(props[k]) for k in ("name", "street", "district", "locality", "city", "county", "state") if props.get(k))
    return anchor in compact(address)


def search_places(query: str) -> list[dict]:
    """Cache and serialize user-triggered Photon requests, at most one per second."""
    global _last_request
    key = (settings.geocoder_url, normalize(query))
    with _lock:
        cached = _cache.get(key)
        if cached and time.monotonic() - cached[0] < 86400:
            _cache.move_to_end(key)
            return cached[1]
        delay = 1.05 - (time.monotonic() - _last_request)
        if delay > 0:
            time.sleep(delay)
        _last_request = time.monotonic()
        search_query = coarse_query(query)
        response = httpx.get(
            settings.geocoder_url,
            params={"q": search_query, "limit": 5, "lang": "en", "countrycode": "IN"},
            headers={"User-Agent": "JanSahayakAI/0.1 (citizen-confirmed complaint location)"},
            timeout=12,
        )
        response.raise_for_status()
        features = response.json().get("features", [])
        matches, seen = [], set()
        for feature in features:
            try:
                props = feature["properties"]
                if props.get("countrycode", "").upper() != "IN":
                    continue
                if not relevant(search_query, props):
                    continue
                lng, lat = map(float, feature["geometry"]["coordinates"][:2])
                if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                    continue
                name = str(props.get("name") or props.get("street") or "")
                if not name:
                    continue
                label = ", ".join(dict.fromkeys(str(props[k]) for k in ("name", "street", "district", "city", "county", "state") if props.get(k)))[:500]
                point = (round(lat, 5), round(lng, 5), label)
                if point in seen:
                    continue
                seen.add(point)
                kind = props.get("type") or props.get("osm_value", "")
                if kind in {"city", "town", "village"}:
                    precision = "city"
                elif kind in {"county", "state", "administrative"}:
                    precision = "district"
                elif props.get("osm_key") == "highway" or kind == "street":
                    precision = "street"
                elif kind in {"suburb", "quarter", "neighbourhood", "locality", "district", "hamlet"}:
                    precision = "area"
                else:
                    precision = "landmark" if props.get("osm_key") in {"amenity", "shop", "tourism", "building", "railway"} else "unknown"
                matches.append({"lat": lat, "lng": lng, "label": label, "precision": precision,
                    "source": "confirmed_geocoder", "provider": "Photon / OpenStreetMap",
                    "osm_id": str(props.get("osm_id", ""))[:50], "query": query,
                    "district": props.get("county") or props.get("city"), "approximate": True})
            except (KeyError, ValueError, TypeError, IndexError):
                continue
        _cache[key] = (time.monotonic(), matches[:3])
        while len(_cache) > 256:
            _cache.popitem(last=False)
        return matches[:3]


def resolve_location(text: str, district: str | None) -> dict:
    """Return map candidates, never silently asserting an exact incident location."""
    masked, _ = mask_pii(text)
    safe_district, _ = mask_pii(district or "")
    mention = get_structured(LocationMention).invoke([
        SystemMessage(content=(
            "Extract the ISSUE location from a Hindi, Awadhi, Bhojpuri, Hinglish or English complaint. "
            "source_phrases must be exact verbatim substrings of the input naming places/landmarks/addresses. "
            "Do not extract the speaker's residence as the issue location unless the issue is explicitly there. "
            "Generic 'my house', 'here', 'near me', 'hamare gaon', 'yahan' without a named place is not resolvable: return no query. "
            "search_query should contain ONLY the named location terms, optionally transliterated into English. "
            "Preserve locality and city; omit civic issue words, phone numbers, names of people, and duration. "
            "Never invent a city, landmark or coordinates. explicit_city is true only if a city/district is explicitly in the text. "
            "precision is the specificity of the CITIZEN'S description: named facility=landmark, named road=street, locality/block=area, city alone=city, district alone=district. "
            "If distinct issues are described in different locations, set multiple_issue_locations true. "
            "The separate district hint is only a fallback; explicit place information in the complaint always wins."
        )),
        HumanMessage(content=f"Complaint:\n{masked}\n\nFallback district hint: {safe_district or '(none)'}"),
    ])
    if mention.multiple_issue_locations:
        return {"status": "multiple_locations", "candidates": [], "message": "Different issue locations were mentioned. Please file each location separately or identify the location for this complaint."}
    grounded = mention.source_phrases and all(normalize(p) in normalize(masked) for p in mention.source_phrases if p.strip())
    generic = {"here", "near me", "my house", "my home", "hamare gaon", "hamare ghar", "mere ghar", "yahan", "यहां", "यहाँ", "मेरे घर", "हमारे गांव", "हमारे गाँव", "हमार घर", "हमरा घरे", "हमरे गांव", "hamar ghar", "hamra ghare"}
    if mention.source_phrases and all(normalize(p).strip(".,।") in generic for p in mention.source_phrases):
        grounded = False
    if not mention.search_query or not grounded or not any(p.strip() for p in mention.source_phrases):
        return {"status": "needs_details", "candidates": [], "message": "Please name the village, area, road or nearby landmark and city/district."}
    query, _ = mask_pii(mention.search_query)
    if any(tag in query for tag in ("<PHONE>", "<AADHAAR>", "<EMAIL>", "<PERSON>")):
        return {"status": "needs_details", "candidates": [], "message": "Please provide a public place or landmark without personal identifiers."}
    if safe_district and not mention.explicit_city and normalize(safe_district) not in normalize(query):
        query = f"{query}, {safe_district}"
    # Keep the grounded written address usable when the map provider is unavailable.
    written = {"label": ", ".join(mention.source_phrases),
               "source": "confirmed_text", "precision": "unknown",
               "source_phrases": mention.source_phrases}
    text_location = {"written_location": written} if mention.precision in {"landmark", "street", "area"} else {}
    try:
        matches = search_places(query[:300])
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return {"status": "unavailable", "candidates": [], **text_location,
                "message": "Map lookup is temporarily unavailable. Confirm the written issue address below, or choose a map pin."}
    # A point near a street or facility cannot make an area-only description exact.
    precision_rank = {"pin": 0, "landmark": 1, "street": 2, "area": 3, "city": 4, "district": 5, "unknown": 6}
    matches = [dict(match, precision=max([mention.precision, match["precision"]], key=lambda p: precision_rank[p])) for match in matches]
    return {"status": "candidates" if matches else "not_found", "query": query, **text_location,
            "source_phrases": mention.source_phrases, "candidates": matches,
            "message": "Confirm the suggested area, or move the pin to the actual issue." if matches else "No reliable map match was found. Add a nearby landmark and district, or choose a pin.",
            "attribution": "© OpenStreetMap contributors · Photon"}
