"""Fast TwiML responses; transcription and Sarvam synthesis happen in the worker."""
from xml.etree import ElementTree as ET
import time
from app.channels.provider import public_url, xml_response, say, audio_url
from app.channels.service import tr, issue_prompt
from app.intake.masking import mask_pii


def consent_twiml(attempt=0):
    root = ET.Element("Response")
    if attempt > 2:
        say(root, "कोई चयन नहीं मिला। कृपया फिर कॉल करें।")
        ET.SubElement(root, "Hangup")
    else:
        gather = ET.SubElement(root, "Gather", {"input": "dtmf", "numDigits": "1", "timeout": "8", "actionOnEmptyResult": "true", "method": "POST", "action": public_url(f"/webhooks/twilio/voice/consent?attempt={attempt + 1}")})
        say(gather, "जनसहायक एआई में आपका स्वागत है। आपकी आवाज़ रिकॉर्ड होगी और शिकायत समझने के लिए एआई तथा आवाज़ सेवा प्रदाता को भेजी जाएगी। निजी पहचान पत्र की जानकारी न दें। सहमति देकर हिंदी के लिए 1 दबाएं। भोजपुरी के लिए 3, अवधी के लिए 4 दबाएं। इन क्षेत्रीय भाषाओं की आवाज़ सुविधा परीक्षण में है।")
        say(gather, "Welcome to JanSahayak AI. Your recording will be processed by AI and speech providers to register your complaint. Do not share private IDs. To consent and continue in English, press 2. Otherwise, hang up.", "en")
    return xml_response(root)


def waiting_twiml(turn, count=0):
    root = ET.Element("Response")
    if count >= 60:
        say(root, "Processing is taking longer than expected. Please try again later.", "en")
        say(root, "प्रक्रिया में अधिक समय लग रहा है। कृपया बाद में प्रयास करें।")
        ET.SubElement(root, "Hangup")
    else:
        if count in (0, 15, 30):
            say(root, "कृपया प्रतीक्षा करें। Please wait.")
        ET.SubElement(root, "Pause", {"length": "2"})
        ET.SubElement(root, "Redirect", {"method": "POST"}).text = public_url(f"/webhooks/twilio/voice/poll?turn={turn}&wait={count + 1}")
    return xml_response(root)


def render_voice(conv):
    root = ET.Element("Response")
    state, turn = conv["state"], conv["version"]
    language = state.get("language", "hi")
    if state.get("stage") == "consent":
        return consent_twiml()
    prompt_text, _ = mask_pii(state.get("prompt") or issue_prompt(state))
    stage = state.get("stage", "collect")
    if stage in {"confirm_content", "location_choice"}:
        parent = ET.SubElement(root, "Gather", {"input": "dtmf", "numDigits": "1", "timeout": "12", "method": "POST", "actionOnEmptyResult": "true", "action": public_url(f"/webhooks/twilio/voice/input?turn={turn}")})
    else:
        parent = root
    if state.get("audio_id") and state.get("audio_expires", 0) > time.time():
        ET.SubElement(parent, "Play").text = audio_url(state["audio_id"])
    else:
        say(parent, prompt_text, language)
    if stage in {"done", "cancelled"}:
        ET.SubElement(root, "Hangup")
    elif stage not in {"confirm_content", "location_choice"}:
        say(root, tr(state, "Speak after the beep, up to 55 seconds. Press hash when finished.", "बीप के बाद 55 सेकंड तक बोलें। पूरा होने पर हैश दबाएं।"), language)
        ET.SubElement(root, "Record", {"maxLength": "55", "timeout": "5", "finishOnKey": "#", "playBeep": "true", "method": "POST",
            "action": public_url(f"/webhooks/twilio/voice/recorded?turn={turn}"),
            "recordingStatusCallback": public_url(f"/webhooks/twilio/voice/recording?turn={turn}"),
            "recordingStatusCallbackMethod": "POST", "recordingStatusCallbackEvent": "completed"})
    return xml_response(root)
