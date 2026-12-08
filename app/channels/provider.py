"""Small Twilio REST adapter; no SDK or client-side credentials required."""
import base64
import hashlib
import hmac
import re
import time
from urllib.parse import urlparse, urljoin
from xml.etree import ElementTree as ET

import httpx

from app.core.config import settings

SID = re.compile(r"^(?:SM|MM|CA|RE|ME)[0-9a-fA-F]{32}$")
NUMBER = re.compile(r"^\+[1-9]\d{6,14}$")
AUDIO_TYPES = {"audio/ogg": "ogg", "audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/wav": "wav", "audio/x-wav": "wav", "audio/mp4": "m4a", "audio/webm": "webm"}


def readiness() -> dict:
    try:
        base = urlparse(settings.twilio_public_base_url)
        origin_ok = base.scheme == "https" and bool(base.hostname) and base.path in ("", "/") and not base.query and not base.fragment and not base.username and not base.password and base.port in (None, 443)
    except ValueError:
        origin_ok = False
    credentials = bool(re.fullmatch(r"AC[0-9a-fA-F]{32}", settings.twilio_account_sid) and settings.twilio_auth_token)
    common = settings.twilio_enabled and origin_ok and credentials
    wa = settings.twilio_whatsapp_from
    return {"enabled": settings.twilio_enabled, "credentials_configured": credentials, "public_url_configured": origin_ok,
            "whatsapp_ready": bool(common and wa.startswith("whatsapp:") and NUMBER.fullmatch(wa[9:])),
            "voice_ready": bool(common and NUMBER.fullmatch(settings.twilio_phone_number))}


def public_url(path: str) -> str:
    return settings.twilio_public_base_url + path


def signature(url: str, parameters) -> str:
    """Twilio's default form signature: sorted keys and unique sorted values."""
    material = url
    for key in sorted(set(parameters.keys())):
        values = parameters.getlist(key) if hasattr(parameters, "getlist") else [parameters[key]]
        material += "".join(key + str(value) for value in sorted(set(values)))
    return base64.b64encode(hmac.new(settings.twilio_auth_token.encode(), material.encode(), hashlib.sha1).digest()).decode()


def xml_response(root: ET.Element) -> str:
    return '<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(root, encoding="unicode")


def say(parent, text: str, language: str = "hi"):
    ET.SubElement(parent, "Say", {"voice": "Polly.Aditi", "language": "en-IN" if language == "en" else "hi-IN"}).text = text


def audio_token(audio_id: str, expires: int) -> str:
    return hmac.new(settings.twilio_auth_token.encode(), f"{audio_id}:{expires}".encode(), hashlib.sha256).hexdigest()


def audio_url(audio_id: str) -> str:
    expires = int(time.time()) + 1800
    return public_url(f"/webhooks/twilio/audio/{audio_id}.wav?expires={expires}&token={audio_token(audio_id, expires)}")


def download_media(url: str, maximum: int) -> tuple[bytes, str]:
    """Only authenticated account media, then credential-free signed Twilio CDN redirects."""
    parsed = urlparse(url)
    prefix = f"/2010-04-01/Accounts/{settings.twilio_account_sid}/"
    if parsed.scheme != "https" or parsed.hostname != "api.twilio.com" or parsed.port not in (None, 443) or parsed.username or parsed.password or not parsed.path.startswith(prefix) or parsed.query or parsed.fragment:
        raise ValueError("Invalid Twilio media URL")
    # Exact resource paths prevent arbitrary API calls or cross-account media access.
    if not re.fullmatch(re.escape(prefix) + r"(?:Messages/(?:SM|MM)[0-9a-fA-F]{32}/Media/ME[0-9a-fA-F]{32}|Recordings/RE[0-9a-fA-F]{32}\.wav)", parsed.path):
        raise ValueError("Unsupported Twilio media resource")
    auth = (settings.twilio_account_sid, settings.twilio_auth_token)
    with httpx.Client(timeout=20, follow_redirects=False) as client:
        for _ in range(4):
            with client.stream("GET", url, auth=auth) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    url = urljoin(url, response.headers.get("location", ""))
                    target = urlparse(url)
                    if target.scheme != "https" or target.hostname not in {"mms.twiliocdn.com", "media.twiliocdn.com", "s3-external-1.amazonaws.com"} or target.username or target.password or target.port not in (None, 443):
                        raise ValueError("Unsafe Twilio media redirect")
                    auth = None  # Never forward the account credential to the CDN.
                    continue
                response.raise_for_status()
                if int(response.headers.get("content-length", "0")) > maximum:
                    raise ValueError("Media exceeds upload limit")
                content = bytearray()
                for chunk in response.iter_bytes(65536):
                    content.extend(chunk)
                    if len(content) > maximum:
                        raise ValueError("Media exceeds upload limit")
                if not content:
                    raise ValueError("Empty media")
                return bytes(content), response.headers.get("content-type", "").split(";")[0].lower()
    raise ValueError("Too many media redirects")


def send_whatsapp(outbox_id: str, sender: str, peer: str, body: str) -> str:
    """Reply only to an inbound participant; callers decide delivery retry policy."""
    response = httpx.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json",
        auth=(settings.twilio_account_sid, settings.twilio_auth_token),
        data={"From": sender, "To": peer, "Body": body[:1500],
              "StatusCallback": public_url(f"/webhooks/twilio/message-status/{outbox_id}")}, timeout=15,
    )
    response.raise_for_status()
    sid = str(response.json().get("sid", ""))
    if not re.fullmatch(r"(?:SM|MM)[0-9a-fA-F]{32}", sid):
        raise ValueError("Missing outbound message identifier")
    return sid
