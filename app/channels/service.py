"""One channel conversation flow, reusing the existing located complaint pipeline."""
import copy
import math

from app.core.config import settings
from app.core.db import audit
from app.core.errors import AIServiceUnavailable
from app.intake import sessions
from app.intake.location import resolve_location
from app.intake.masking import mask_pii
from app.intake.photo import analyze_photo
from app.intake.stt import transcribe
from app.channels.provider import AUDIO_TYPES, download_media

AGREE = {"agree", "yes", "सहमत", "हाँ", "हां", "1"}
CONFIRM = {"confirm", "yes", "हाँ", "हां", "सही", "1"}
REPEAT = {"repeat", "no", "नहीं", "फिर से", "2"}
DIALECTS = {"english": "en", "hindi": "hi", "हिन्दी": "hi", "हिंदी": "hi", "bhojpuri": "bhojpuri", "भोजपुरी": "bhojpuri", "awadhi": "awadhi", "अवधी": "awadhi"}


def initial_state(language="hi") -> dict:
    return {"stage": "consent", "language": language, "draft": "", "consented": False}


def tr(state, english, hindi):
    return english if state.get("language") == "en" else hindi


def prompt(state, text, stage=None):
    state["prompt"] = text[:1500]
    if stage:
        state["stage"] = stage
    return state


def consent_prompt(state):
    return prompt(state, "JanSahayak AI: We use AI to understand complaints. Audio/photos go to configured speech/vision providers; drafts are stored for processing. Send only public issue details, no IDs or faces. Reply AGREE to continue, CANCEL to stop.\nशिकायत समझने के लिए एआई का उपयोग होगा। आवाज़/फोटो सेवा प्रदाताओं को भेजे जाएंगे। निजी दस्तावेज़ या चेहरे न भेजें। जारी रखने के लिए सहमत लिखें।", "consent")


def issue_prompt(state):
    return tr(state, "Describe the civic issue, a nearby public landmark and city/district. On WhatsApp you may send a voice note, one public-infrastructure photo, or the issue's location pin. Do not share private IDs.", "समस्या, पास का सार्वजनिक स्थान और शहर/जिला बताएं। WhatsApp पर आवाज़, सार्वजनिक समस्या की एक फोटो या समस्या का लोकेशन पिन भेज सकते हैं। निजी पहचान पत्र न भेजें।")


def _location_options(state, candidates):
    state["candidates"] = candidates[:3]
    lines = [tr(state, "Confirm the issue location (map matches may cover an approximate area):", "समस्या के स्थान की पुष्टि करें (नक्शे का मिलान अनुमानित क्षेत्र हो सकता है):")]
    lines.extend(f"{index + 1}. {item['label'][:250]} ({item.get('precision', 'unknown')})" for index, item in enumerate(state["candidates"]))
    lines.append(tr(state, "Reply with its number, or 9 and then a different landmark. On WhatsApp you can share the issue's map pin instead.", "स्थान का नंबर भेजें, या 9 भेजकर दूसरा सार्वजनिक स्थान बताएं। WhatsApp पर समस्या का नक्शा पिन भी भेज सकते हैं।"))
    return prompt(state, "\n".join(lines), "location_choice")


def _complete(conn, state, result, channel):
    if not result.get("done"):
        state["session_id"] = result["session_id"]
        return prompt(state, result.get("question") or issue_prompt(state), "intake")
    if state.get("media_review"):
        with conn.cursor() as cur:
            cur.execute("UPDATE grievances SET needs_review = TRUE, review_reason = concat_ws(', ', NULLIF(review_reason, ''), 'channel_media_confidence') WHERE public_id = %s RETURNING id", (result["public_id"],))
            row = cur.fetchone()
            cur.execute("UPDATE tasks SET needs_review = TRUE WHERE grievance_id = %s", (row["id"],))
        result["needs_review"] = True
        audit(conn, "system", "channel_media_review_required", "grievance", result["public_id"], {})
    state["public_id"] = result["public_id"]
    departments = ", ".join(result.get("departments", []))
    text = tr(state, f"Complaint registered: {result['public_id']}. Responsible departments: {departments or 'officer review'}. Keep this reference. Each department has linked work under this complaint.", f"शिकायत दर्ज: {result['public_id']}। संबंधित विभाग: {departments or 'अधिकारी समीक्षा'}। यह नंबर सुरक्षित रखें। सभी विभागों का कार्य इसी शिकायत से जुड़ा है।")
    if result.get("needs_review"):
        text += tr(state, " An officer will review uncertain details.", " अनिश्चित विवरण अधिकारी की समीक्षा में हैं।")
    if settings.public_web_url and channel == "whatsapp":
        text += f"\n{settings.public_web_url}/citizen/track?id={result['public_id']}"
    state["session_id"] = result.get("session_id")
    if channel == "whatsapp":
        text += tr(state, "\nSend NEW for another complaint.", "\nनई शिकायत के लिए NEW लिखें।")
    else:
        text += tr(state, f" Your reference again is {result['public_id']}. Thank you.", f" आपकी शिकायत संख्या फिर से: {result['public_id']}। धन्यवाद।")
    return prompt(state, text, "done")


def _continue(conn, state, channel, text):
    if state.get("session_id"):
        location = state.get("location", {})
        options = {}
        if location:
            options = {"lat": location["lat"], "lng": location["lng"], "location_resolution": {key: location[key] for key in ("source", "precision", "label", "provider", "query", "osm_id") if key in location}}
        return _complete(conn, state, sessions.reply(conn, state["session_id"], text or location.get("label", "Location confirmed"), **options), channel)
    if not state.get("draft", "").strip():
        return prompt(state, issue_prompt(state), "collect")
    if not state.get("location"):
        try:
            found = resolve_location(state["draft"], None)
        except AIServiceUnavailable:
            found = {}
        if found.get("candidates"):
            return _location_options(state, found["candidates"])
        return prompt(state, tr(state, "A location is required before registration. Say a public landmark, village/area and city/district. On WhatsApp you can instead share the issue's location pin (not your current location unless it is the issue site).", "दर्ज करने से पहले समस्या का स्थान जरूरी है। सार्वजनिक स्थान, गांव/इलाका और शहर/जिला बताएं। WhatsApp पर समस्या का लोकेशन पिन भेज सकते हैं; अपना वर्तमान स्थान तभी भेजें जब समस्या वहीं हो।"), "collect")
    location = state["location"]
    resolution = {key: location[key] for key in ("source", "precision", "label", "provider", "query", "osm_id") if key in location}
    result = sessions.start(conn, text=state["draft"], lat=location["lat"], lng=location["lng"],
                            input_mode="twilio_voice" if channel == "voice" else "twilio_whatsapp",
                            district=location.get("district"), location_resolution=resolution,
                            dialect=state.get("language", "hi"))
    return _complete(conn, state, result, channel)


def _text(conn, state, channel, text):
    if state.get("stage") == "location_choice":
        if text == "9":
            state.pop("candidates", None)
            return prompt(state, tr(state, "Describe a different landmark and city/district.", "दूसरा सार्वजनिक स्थान और शहर/जिला बताएं।"), "collect")
        if text.isdigit() and 1 <= int(text) <= len(state.get("candidates", [])):
            state["location"] = state.pop("candidates")[int(text) - 1]
            return _continue(conn, state, channel, "")
        # A correction is a new grounded clue; a bare invalid number is not.
        if text.isdigit():
            return _location_options(state, state["candidates"])
        state.pop("candidates", None)
    if state.get("session_id"):
        return _continue(conn, state, channel, text)
    state["draft"] = (state.get("draft", "") + "\n" + text).strip()[:10000]
    return _continue(conn, state, channel, text)


def _media(state, payload, channel):
    if channel == "voice":
        url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Recordings/{payload['RecordingSid']}.wav"
        declared = "audio/wav"
    else:
        url, declared = payload.get("MediaUrl0", ""), payload.get("MediaContentType0", "").split(";")[0].lower()
        if int(payload.get("NumMedia", 0)) != 1:
            return prompt(state, tr(state, "Send one audio note or photo at a time.", "एक बार में एक आवाज़ संदेश या फोटो भेजें।"))
    if declared not in AUDIO_TYPES and declared not in {"image/jpeg", "image/png"}:
        return prompt(state, tr(state, "Use an OGG/MP3/WAV/M4A/WEBM voice note, a JPEG/PNG photo, or type the issue.", "OGG/MP3/WAV/M4A/WEBM आवाज़, JPEG/PNG फोटो भेजें या समस्या लिखें।"))
    maximum = settings.stt_max_bytes if declared in AUDIO_TYPES else settings.max_upload_bytes
    content, actual = download_media(url, maximum)
    # Some Twilio recording responses use application/octet-stream; the resource is fixed to .wav.
    if actual != declared and not (channel == "voice" and actual in {"audio/x-wav", "application/octet-stream"}):
        raise ValueError("Media type does not match the webhook")
    previous = state.get("resume_stage", state.get("stage", "collect"))
    if declared in AUDIO_TYPES:
        transcript = transcribe(content, "complaint." + AUDIO_TYPES[declared], "en" if state.get("language") == "en" else "hi")
        pending = transcript.get("text", "").strip()
        if not pending:
            return prompt(state, tr(state, "The recording was unclear. Please repeat or type the issue.", "आवाज़ स्पष्ट नहीं थी। दोबारा बोलें या समस्या लिखें।"))
        state["media_review"] = state.get("media_review", False) or float(transcript.get("confidence", 0)) < settings.stt_review_threshold
    else:
        draft = analyze_photo(content, str(payload.get("Body", ""))[:2000], state.get("language", "hi"))
        pending = draft.complaint_draft
        state["media_review"] = state.get("media_review", False) or draft.confidence < settings.review_threshold
    state.update(pending=pending[:3000], resume_stage=previous)
    safe_text, _ = mask_pii(pending[:1000])
    return prompt(state, tr(state, f"Suggested transcript/draft: {safe_text}\nReply 1 to confirm, 2 to repeat, or type a correction on WhatsApp. Nothing is registered yet.", f"सुझाया गया पाठ: {safe_text}\nपुष्टि के लिए 1, दोबारा देने के लिए 2 भेजें, या WhatsApp पर सही पाठ लिखें। अभी शिकायत दर्ज नहीं हुई है।"), "confirm_content")


def advance(conn, old_state, channel, payload, kind="message") -> dict:
    """Called transactionally after authenticated inbound delivery; never guesses a pin."""
    state = copy.deepcopy(old_state or initial_state())
    text = str(payload.get("Body") or payload.get("Digits") or "").strip()[:10000]
    command = text.casefold()
    if kind == "recording_failed":
        return prompt(state, tr(state, "The recording was unavailable. Please record again after the beep.", "रिकॉर्डिंग उपलब्ध नहीं हुई। कृपया बीप के बाद दोबारा बोलें।"))
    if command in {"cancel", "stop", "रद्द"}:
        if state.get("session_id") and state.get("stage") != "done":
            with conn.cursor() as cur:
                cur.execute("UPDATE intake_sessions SET status = 'cancelled', updated_at = now() WHERE id = %s AND status = 'active'", (state["session_id"],))
        return prompt(initial_state(state.get("language", "hi")), tr(state, "Draft cancelled. Send NEW to begin again.", "ड्राफ्ट रद्द हुआ। फिर शुरू करने के लिए NEW लिखें।"), "cancelled")
    if command in DIALECTS:
        state["language"] = DIALECTS[command]
        return consent_prompt(state) if not state.get("consented") else prompt(state, issue_prompt(state))
    if command in {"new", "start", "नई शिकायत"}:
        if state.get("session_id") and state.get("stage") != "done":
            return prompt(state, tr(state, "An intake is in progress. Reply to its question or send CANCEL before NEW.", "शिकायत का ड्राफ्ट चल रहा है। सवाल का जवाब दें या NEW से पहले CANCEL लिखें।"))
        return consent_prompt(initial_state(state.get("language", "hi")))
    if not state.get("consented"):
        if command in AGREE:
            state.update(consented=True, stage="collect")
            buffered = state.pop("buffered", None)
            return advance(conn, state, channel, buffered, "message") if buffered else prompt(state, issue_prompt(state))
        if not state.get("buffered") and (text or payload.get("MediaUrl0") or payload.get("Latitude")):
            state["buffered"] = payload
        return consent_prompt(state)
    if state.get("stage") == "done":
        return prompt(state, tr(state, f"Your complaint reference is {state['public_id']}. Send NEW to report another issue.", f"आपकी शिकायत संख्या {state['public_id']} है। दूसरी शिकायत के लिए NEW लिखें।"))
    if state.get("stage") == "confirm_content" and command in CONFIRM | REPEAT:
        previous = state.pop("resume_stage", "collect")
        pending = state.pop("pending", "")
        state["stage"] = previous
        if command in REPEAT:
            return prompt(state, tr(state, "Please repeat the recording or send a corrected description.", "कृपया दोबारा बोलें या सही विवरण भेजें।"))
        return _text(conn, state, channel, pending)
    if payload.get("Latitude") is not None and payload.get("Longitude") is not None:
        if state.get("stage") == "confirm_content":
            return prompt(state, tr(state, "Confirm or correct the suggested text first (1 confirms, 2 repeats), then share the issue location.", "पहले सुझाए पाठ की पुष्टि या सुधार करें (1 पुष्टि, 2 दोबारा), फिर समस्या का स्थान भेजें।"))
        lat, lng = float(payload["Latitude"]), float(payload["Longitude"])
        if not (math.isfinite(lat) and math.isfinite(lng) and -90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValueError("Invalid location coordinates")
        state["location"] = {"lat": lat, "lng": lng, "source": "user_pin", "precision": "pin", "label": str(payload.get("Label") or payload.get("Address") or "Citizen-shared issue location")[:500], "provider": "WhatsApp location share"}
        state.pop("candidates", None)
        return _continue(conn, state, channel, "")
    if kind == "recording" or int(payload.get("NumMedia", 0)):
        return _media(state, payload, channel)
    if not text:
        return prompt(state, issue_prompt(state))
    if state.get("stage") == "confirm_content":
        state["stage"] = state.pop("resume_stage", "collect")
        state.pop("pending", None)
    return _text(conn, state, channel, text)
