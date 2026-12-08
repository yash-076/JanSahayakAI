import { useEffect, useState } from "react";
import { api } from "../api";
import MapPinPicker from "../components/MapPinPicker";
import TrackSection from "../components/TrackSection";
import VoiceRecorder from "../components/VoiceRecorder";
import { useLang } from "../context/LangContext";

function speakText(text, langCode, muted) {
  if (muted || !text || typeof window === "undefined" || !("speechSynthesis" in window)) {
    return;
  }
  try {
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    const targetLang = langCode === "en" ? "en-IN" : "hi-IN";
    utter.lang = targetLang;
    const voices = window.speechSynthesis.getVoices();
    const match = voices.find((v) => v.lang.toLowerCase().startsWith(targetLang.toLowerCase().slice(0, 2)));
    if (match) utter.voice = match;
    window.speechSynthesis.speak(utter);
  } catch {
    // Graceful fallback: text is always visible in chat bubble
  }
}

export default function Citizen() {
  const { lang, t } = useLang();
  const [tab, setTab] = useState("chat");
  const [sessionId, setSessionId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [inputText, setInputText] = useState("");
  const [lat, setLat] = useState(null);
  const [lng, setLng] = useState(null);
  const [locationText, setLocationText] = useState("");
  const [showMap, setShowMap] = useState(false);
  const [photoFile, setPhotoFile] = useState(null);
  const [photoPreview, setPhotoPreview] = useState("");
  const [muted, setMuted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [pendingTranscript, setPendingTranscript] = useState(null);
  const [finalResult, setFinalResult] = useState(null);
  const [originalText, setOriginalText] = useState("");
  const [maskedText, setMaskedText] = useState("");

  useEffect(() => {
    return () => {
      if (photoPreview) URL.revokeObjectURL(photoPreview);
    };
  }, [photoPreview]);

  const handlePhotoChange = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (photoPreview) URL.revokeObjectURL(photoPreview);
    setPhotoFile(file);
    setPhotoPreview(URL.createObjectURL(file));
  };

  const handleCompletion = async (res, rawCombined) => {
    setFinalResult(res);
    setOriginalText(rawCombined);
    try {
      const detail = await api.getGrievance(res.public_id);
      setMaskedText(detail.masked_text || rawCombined);
    } catch {
      setMaskedText(rawCombined);
    }
    if (photoFile && res.tasks?.length > 0) {
      try {
        await api.uploadEvidence(res.tasks[0].id, { kind: "before", file: photoFile });
      } catch {
        // Optional before-photo upload failure should not block confirmation
      }
    }
  };

  const applyResponse = async (res, citizenText) => {
    if (res.needs_confirmation) {
      setPendingTranscript(res.transcript || "");
      return;
    }

    const updatedMsgs = [...messages, { role: "citizen", text: citizenText }];
    if (res.done) {
      setMessages(updatedMsgs);
      setSessionId(res.session_id);
      const allCitizen = updatedMsgs
        .filter((m) => m.role === "citizen")
        .map((m) => m.text)
        .join("\n");
      await handleCompletion(res, allCitizen);
      return;
    }

    const q = res.question || "";
    const respLang = res.language || lang;
    updatedMsgs.push({ role: "assistant", text: q, lang: respLang });
    setMessages(updatedMsgs);
    setSessionId(res.session_id);
    speakText(q, respLang, muted);
  };

  const sendText = async (textToSend) => {
    const clean = textToSend.trim();
    if (!clean || busy) return;
    setBusy(true);
    setError("");
    setPendingTranscript(null);
    const combined = !sessionId && locationText.trim() ? `${clean} (${locationText.trim()})` : clean;

    try {
      const res = sessionId
        ? await api.intakeReply(sessionId, { text: clean })
        : await api.intakeStart({ text: combined, lat, lng, input_mode: "text" });
      setInputText("");
      await applyResponse(res, combined);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const sendAudio = async (blob, filename) => {
    if (busy) return;
    setBusy(true);
    setError("");
    setPendingTranscript(null);
    try {
      const res = sessionId
        ? await api.intakeReplyAudio(sessionId, {
            audioBlob: blob,
            filename: filename || "reply.webm",
            language_hint: lang,
          })
        : await api.intakeStartAudio({
            audioBlob: blob,
            filename: filename || "complaint.webm",
            lat,
            lng,
            language_hint: lang,
          });
      if (res.needs_confirmation) {
        setPendingTranscript(res.transcript || "");
      } else {
        await applyResponse(res, res.transcript || "[Voice]");
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const resetChat = () => {
    setSessionId(null);
    setMessages([]);
    setFinalResult(null);
    setPendingTranscript(null);
    setOriginalText("");
    setMaskedText("");
    setInputText("");
    setError("");
  };

  return (
    <div>
      <div className="tabs">
        <button
          type="button"
          className={`tab-btn ${tab === "chat" ? "active" : ""}`}
          onClick={() => setTab("chat")}
        >
          💬 {t("File Complaint", "शिकायत दर्ज करें")}
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "track" ? "active" : ""}`}
          onClick={() => setTab("track")}
        >
          🔍 {t("Track & Confirm", "स्थिति देखें / पुष्टि करें")}
        </button>
      </div>

      {tab === "track" ? (
        <TrackSection initialId={finalResult?.public_id || ""} />
      ) : (
        <>
          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.75rem" }}>
              <h2 style={{ margin: 0, fontSize: "1.15rem" }}>
                {t("Tell us what is wrong", "अपनी समस्या बताएं")}
              </h2>
              <div style={{ display: "flex", gap: "0.5rem" }}>
                <button
                  type="button"
                  className="btn btn-outline"
                  onClick={() => setMuted((m) => !m)}
                >
                  {muted ? "🔇 " + t("Muted", "म्यूट") : "🔊 " + t("Voice On", "आवाज़ चालू")}
                </button>
                {(sessionId || finalResult) && (
                  <button type="button" className="btn btn-outline" onClick={resetChat}>
                    {t("New Complaint", "नई शिकायत")}
                  </button>
                )}
              </div>
            </div>

            {error && <div className="alert alert-danger">{error}</div>}

            {messages.length > 0 && (
              <div className="chat-feed">
                {messages.map((m, idx) => (
                  <div key={idx} className={`bubble ${m.role}`}>
                    <div>{m.text}</div>
                    {m.role === "assistant" && (
                      <div className="bubble-meta">
                        <span>{t("AI-generated suggestion", "एआई-जनित सुझाव")}</span>
                        <button
                          type="button"
                          className="btn btn-outline"
                          style={{ padding: "0.2rem 0.55rem", fontSize: "0.82rem" }}
                          onClick={() => speakText(m.text, m.lang || lang, false)}
                        >
                          🔊 {t("Replay", "दोबारा सुनें")}
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}

            {pendingTranscript !== null && (
              <div className="alert alert-warn">
                <p style={{ marginTop: 0, fontWeight: 700 }}>
                  {t("Did we hear this correctly?", "क्या हमने सही सुना?")}
                </p>
                <textarea
                  className="textarea-input"
                  rows={2}
                  value={pendingTranscript}
                  onChange={(e) => setPendingTranscript(e.target.value)}
                />
                <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.5rem", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy || !pendingTranscript.trim()}
                    onClick={() => sendText(pendingTranscript)}
                  >
                    {t("Yes, this is correct / Edit and send", "हाँ, यह सही है / भेजें")}
                  </button>
                </div>
              </div>
            )}

            {!finalResult && (
              <>
                <div className="input-row">
                  <VoiceRecorder disabled={busy} onRecorded={sendAudio} />
                  <input
                    type="text"
                    className="text-input"
                    placeholder={t(
                      "Type your complaint or answer here...",
                      "यहाँ अपनी शिकायत या जवाब लिखें..."
                    )}
                    value={inputText}
                    onChange={(e) => setInputText(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        sendText(inputText);
                      }
                    }}
                  />
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy || !inputText.trim()}
                    onClick={() => sendText(inputText)}
                  >
                    {busy ? "..." : t("Send", "भेजें")}
                  </button>
                </div>

                {sessionId && (
                  <div style={{ marginTop: "0.6rem" }}>
                    <button
                      type="button"
                      className="btn btn-outline"
                      disabled={busy}
                      onClick={() => sendText("pata nahi")}
                    >
                      ⏭ {t("Skip this question / Pata nahi", "यह सवाल छोड़ें / पता नहीं")}
                    </button>
                  </div>
                )}

                {!sessionId && (
                  <div style={{ marginTop: "0.85rem", display: "flex", gap: "0.65rem", flexWrap: "wrap", alignItems: "center" }}>
                    <button
                      type="button"
                      className="btn btn-outline"
                      onClick={() => setShowMap((v) => !v)}
                    >
                      📍 {showMap ? t("Hide map & address", "नक्शा छुपाएं") : t("Add location / map pin", "लोकेशन / पिन जोड़ें")}
                    </button>

                    <label className="btn btn-outline" style={{ cursor: "pointer" }}>
                      📷 {t("Attach photo (optional)", "फोटो जोड़ें (वैकल्पिक)")}
                      <input
                        type="file"
                        accept="image/jpeg,image/png"
                        style={{ display: "none" }}
                        onChange={handlePhotoChange}
                      />
                    </label>
                  </div>
                )}

                {photoPreview && !finalResult && (
                  <div>
                    <img src={photoPreview} alt="Complaint preview" className="photo-preview" />
                  </div>
                )}

                {showMap && !sessionId && (
                  <MapPinPicker
                    lat={lat}
                    lng={lng}
                    onChange={(la, ln) => {
                      setLat(la);
                      setLng(ln);
                    }}
                    locationText={locationText}
                    onLocationTextChange={setLocationText}
                  />
                )}
              </>
            )}
          </div>

          {finalResult && (
            <>
              <div className="card">
                <div className="alert alert-ok" style={{ marginBottom: "0.75rem" }}>
                  <strong>{t("Complaint Registered", "शिकायत दर्ज हो गई")}: </strong>
                  <span style={{ fontSize: "1.15rem" }}>{finalResult.public_id}</span>
                </div>

                {finalResult.needs_review && (
                  <div className="alert alert-warn">
                    {t(
                      "Flagged for review: A human officer will check this complaint.",
                      "समीक्षा के लिए चिह्नित: एक अधिकारी इस शिकायत की जांच करेंगे।"
                    )}
                  </div>
                )}

                <h3 style={{ margin: "0.5rem 0" }}>
                  {t("Routed Tasks (AI-generated suggestion)", "विभाग को भेजे गए कार्य (एआई-जनित सुझाव)")}
                </h3>
                {(finalResult.tasks || []).map((task) => (
                  <div
                    key={task.id}
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      padding: "0.55rem 0",
                      borderBottom: "1px solid var(--border)",
                      flexWrap: "wrap",
                      gap: "0.4rem",
                    }}
                  >
                    <span>
                      <strong>
                        {finalResult.public_id}-{task.suffix}
                      </strong>{" "}
                      · {task.category}
                    </span>
                    <span style={{ display: "flex", gap: "0.4rem" }}>
                      <span className="badge">{task.department || t("Review", "समीक्षा")}</span>
                      <span className="badge badge-warn">{task.urgency}</span>
                    </span>
                  </div>
                ))}
              </div>

              <div className="card">
                <h3 style={{ marginTop: 0 }}>🔒 {t("Your Privacy", "आपकी गोपनीयता")}</h3>
                <p style={{ color: "var(--muted)", marginTop: 0 }}>
                  {t(
                    "Your personal details were hidden before AI processing.",
                    "एआई प्रोसेसिंग से पहले आपकी व्यक्तिगत जानकारी छुपा दी गई थी।"
                  )}
                </p>
                <div className="privacy-grid">
                  <div className="privacy-box">
                    <strong>{t("Original text (stored securely)", "मूल संदेश")}</strong>
                    <p style={{ marginBottom: 0 }}>{originalText}</p>
                  </div>
                  <div className="privacy-box">
                    <strong>{t("Masked text (sent to AI)", "मास्क किया गया संदेश (एआई को भेजा गया)")}</strong>
                    <p style={{ marginBottom: 0 }}>{maskedText}</p>
                  </div>
                </div>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
