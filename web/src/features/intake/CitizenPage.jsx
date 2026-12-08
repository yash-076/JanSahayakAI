import ContactChannels from "../../components/ContactChannels";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api";
import MapPinPicker from "../../components/MapPinPicker";
import VoiceRecorder from "../../components/VoiceRecorder";
import useSpeech from "../../hooks/useSpeech";
import LocationSuggestions from "./LocationSuggestions";
import { submitIntake } from "./submitIntake";
import { useLang } from "../../context/LangContext";
import {
  Badge,
  Icon,
  Notice,
  PageHeading,
  Status,
  humanize,
} from "../../components/UI";
export default function Citizen() {
  const { lang, t } = useLang();
  const { speakText, stopSpeech, speechError } = useSpeech();
  const [locationResult, setLocationResult] = useState(null);
  const [confirmedLocation, setConfirmedLocation] = useState(null);
  const [mode, setMode] = useState("text"),
    [text, setText] = useState(""),
    [messages, setMessages] = useState([]),
    [session, setSession] = useState(null),
    [result, setResult] = useState(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [muted, setMuted] = useState(false),
    [district, setDistrict] = useState("Kanpur Nagar"),
    [address, setAddress] = useState(""),
    [lat, setLat] = useState(null),
    [lng, setLng] = useState(null),
    [map, setMap] = useState(false),
    [dialect, setDialect] = useState("hi"),
    [photo, setPhoto] = useState(null),
    [preview, setPreview] = useState(""),
    [draft, setDraft] = useState(null),
    [transcript, setTranscript] = useState(false),
    [photoWarning, setPhotoWarning] = useState("");
  const end = useRef(null);
  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview);
    },
    [preview],
  );
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [messages]);
  const run = async (action) => {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  const clearSuggestedLocation = () => {
    setLocationResult(null);
    if (["confirmed_geocoder", "confirmed_text"].includes(confirmedLocation?.source)) {
      setLat(null);
      setLng(null);
      setConfirmedLocation(null);
    }
  };
  const chooseLocation = (place) => {
    setLat(place.lat ?? null);
    setLng(place.lng ?? null);
    setAddress(place.label);
    if (place.district) {
      const suggestedDistrict = place.district.replace(/\s+District$/i, "");
      if (
        !district
          .toLowerCase()
          .startsWith(`${suggestedDistrict.toLowerCase()} `)
      )
        setDistrict(suggestedDistrict);
    }
    setConfirmedLocation(place);
    setLocationResult(null);
    setMap(place.source !== "confirmed_text");
  };
  const send = () =>
    run(async () => {
      const clean =
        text.trim() ||
        (session && (confirmedLocation?.source === "confirmed_text" || (lat != null && lng != null))
          ? t(
              "I confirm this issue location.",
              "मैं समस्या के इस स्थान की पुष्टि करता हूँ।",
            )
          : "");
      if (!clean) return;
      stopSpeech();
      const body = address.trim()
        ? `${clean}\nLocation: ${address.trim()}`
        : clean;
      const context = [
        ...messages
          .filter((message) => message.role === "citizen")
          .map((message) => message.text),
        body,
      ]
        .join("\n")
        .slice(-20000);
      const location =
        lat != null && lng != null
          ? {
              lat,
              lng,
              location_resolution: confirmedLocation || {
                source: "user_pin",
                precision: "pin",
              },
            }
          : confirmedLocation?.source === "confirmed_text"
            ? { location_resolution: confirmedLocation }
            : {};
      const { response, locationResult: suggested } = await submitIntake({
        submit: () =>
          session
            ? api.intakeReply(session, {
                text: body,
                ...location,
                district: district.trim() || null,
              })
            : api.intakeStart({
                text: body,
                lat,
                lng,
                district: district.trim() || null,
                input_mode: mode === "voice" ? "voice" : "text",
                dialect: mode === "voice" ? dialect : null,
                ...location,
              }),
        resolveLocation: api.resolveLocation,
        context,
        district,
      });
      setLocationResult(suggested);
      if (suggested && !suggested.candidates?.length) setMap(true);
      setText("");
      setTranscript(false);
      setDraft(null);
      setSession(response.session_id);
      setMessages((previous) => [
        ...previous,
        { role: "citizen", text: body },
        ...(response.question
          ? [
              {
                role: "assistant",
                text: response.question,
                language: response.language || lang,
              },
            ]
          : []),
      ]);
      if (response.done) {
        setResult(response);
        if (photo && response.tasks?.length) {
          try {
            await api.uploadEvidence(response.tasks[0].id, {
              kind: "before",
              file: photo,
            });
          } catch (e) {
            setPhotoWarning(
              `Complaint saved. Supporting photo could not be attached: ${e.message}`,
            );
          }
        }
      } else speakText(response.question, response.language || lang, muted);
    });
  const audio = (blob, filename) =>
    run(async () => {
      stopSpeech();
      const name =
        filename ||
        (blob.type.includes("mp4") ? "complaint.m4a" : "complaint.webm");
      const response = await api.transcribeAudio(
        blob,
        name,
        dialect === "en" ? "en" : "hi",
        dialect,
      );
      setText(response.text);
      if (!session) clearSuggestedLocation();
      setTranscript(true);
    });
  const analyze = () =>
    run(async () => {
      const response = await api.analyzePhoto(photo, text, lang);
      setDraft(response);
      setText(response.complaint_draft);
      if (!session) clearSuggestedLocation();
    });
  const changePhoto = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (
      !["image/jpeg", "image/png"].includes(file.type) ||
      file.size > 5 * 1024 * 1024
    ) {
      setError(
        t("Choose a JPEG or PNG up to 5 MB.", "5 MB तक की JPEG या PNG चुनें।"),
      );
      return;
    }
    setError("");
    setPhoto(file);
    setPreview(URL.createObjectURL(file));
    setDraft(null);
  };
  const reset = () => {
    stopSpeech();
    setMessages([]);
    setSession(null);
    setResult(null);
    setText("");
    setDraft(null);
    setPhoto(null);
    setPreview("");
    setTranscript(false);
    setError("");
    setPhotoWarning("");
    setLat(null);
    setLng(null);
    setAddress("");
    setMap(false);
    setConfirmedLocation(null);
    setLocationResult(null);
  };
  return (
    <>
      <ContactChannels />
      <PageHeading
        eyebrow={t("CITIZEN SERVICES", "नागरिक सेवाएं")}
        title={t(
          "Better services begin with your voice.",
          "आपकी आवाज़ से बेहतर जनसेवा।",
        )}
        description={t(
          "Tell us what needs attention. We’ll help it reach the right desk.",
          "अपनी समस्या बताएं। हम इसे सही विभाग तक पहुंचाने में मदद करेंगे।",
        )}
        actions={
          <Link className="btn btn-outline" to="/citizen/track">
            <Icon name="search" />
            {t("Track a complaint", "शिकायत की स्थिति")}
          </Link>
        }
      />
      <div className="citizen-layout">
        <div>
          {result ? (
            <section className="panel success-panel">
              <div className="success-symbol">
                <Icon name="check" size={32} />
              </div>
              <Badge tone="green">
                {t("Successfully registered", "शिकायत दर्ज हुई")}
              </Badge>
              <h2>{t("Your voice is on record.", "आपकी शिकायत दर्ज हो गई।")}</h2>
              <p>
                {t(
                  "Keep this reference to follow every update.",
                  "हर अपडेट के लिए यह आईडी सुरक्षित रखें।",
                )}
              </p>
              <div className="reference-id">{result.public_id}</div>
              {result.needs_review && (
                <Notice tone="warning">
                  {t(
                    "A human officer will review the details before confirming routing.",
                    "रूटिंग की पुष्टि से पहले अधिकारी विवरण की समीक्षा करेंगे।",
                  )}
                </Notice>
              )}
              {result.departments?.length > 1 && (
                <Notice>
                  {t(
                    "Coordinated response across departments",
                    "कई विभागों की संयुक्त कार्रवाई",
                  )}
                  : {result.departments.join(" · ")}
                </Notice>
              )}
              {result.tasks?.map((task) => (
                <div className="result-task" key={task.id}>
                  <div>
                    <strong>{humanize(task.category)}</strong>
                    {task.is_duplicate && (
                      <p className="caption">
                        {t("Linked to original complaint", "मूल शिकायत से जुड़ी")}:{" "}
                        {task.parent_public_id} · {task.report_count}{" "}
                        {t(
                          "reports. Your reference is retained.",
                          "शिकायतें। आपकी आईडी सुरक्षित है।",
                        )}
                      </p>
                    )}
                    <small>
                      {task.department || t("Human review", "अधिकारी समीक्षा")} ·{" "}
                      {task.suffix} ·{" "}
                      {task.related_task_id
                        ? t("Supporting desk", "सहयोगी विभाग")
                        : t("Primary responsibility", "मुख्य जिम्मेदारी")}
                    </small>
                  </div>
                  <Status value={task.urgency} />
                </div>
              ))}
              <Notice tone="warning">{photoWarning}</Notice>
              <div className="button-row">
                <Link
                  to={`/citizen/track?id=${result.public_id}`}
                  className="btn btn-primary"
                >
                  {t("View timeline & time target", "स्थिति और समय लक्ष्य देखें")}
                </Link>
                <button className="btn btn-outline" onClick={reset}>
                  {t("File another complaint", "नई शिकायत करें")}
                </button>
              </div>
            </section>
          ) : (
            <section className="panel intake-panel">
              <div className="panel-heading">
                <div>
                  <h2>{t("File a complaint", "शिकायत दर्ज करें")}</h2>
                  <p>
                    {t(
                      "Choose the way that works for you.",
                      "अपनी सुविधा के अनुसार माध्यम चुनें।",
                    )}
                  </p>
                </div>
                <span className="service-icon">
                  <Icon name="inbox" />
                </span>
              </div>
              <div
                className="input-modes"
                role="group"
                aria-label="Complaint input method"
              >
                {[
                  ["text", "text", t("Type it", "लिखें")],
                  ["voice", "mic", t("Speak it", "बोलें")],
                  ["photo", "image", t("Show it", "फोटो")],
                ].map(([value, icon, label]) => (
                  <button
                    key={value}
                    disabled={busy}
                    aria-pressed={mode === value}
                    className={`input-mode ${mode === value ? "active" : ""}`}
                    onClick={() => setMode(value)}
                  >
                    <Icon name={icon} />
                    {label}
                  </button>
                ))}
              </div>
              {messages.length > 0 && (
                <div className="conversation" aria-live="polite">
                  {messages.map((message, index) => (
                    <div
                      className={`conversation-message ${message.role}`}
                      key={index}
                    >
                      <span className="message-avatar">
                        {message.role === "assistant" ? (
                          <Icon name="layers" size={17} />
                        ) : (
                          t("You", "आप")
                        )}
                      </span>
                      <div>
                        <small>
                          {message.role === "assistant"
                            ? "JanSahayak AI"
                            : t("You", "आप")}
                        </small>
                        <p>{message.text}</p>
                        {message.role === "assistant" && (
                          <button
                            className="text-btn"
                            onClick={() =>
                              speakText(
                                message.text,
                                message.language || lang,
                                false,
                              )
                            }
                          >
                            <Icon name="volume" size={15} />
                            {t("Listen", "सुनें")}
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                  <LocationSuggestions
                    result={locationResult}
                    onChoose={chooseLocation}
                    onChoosePin={() => {
                      setLocationResult(null);
                      setMap(true);
                    }}
                    busy={busy}
                  />
                  <div ref={end} />
                </div>
              )}
              <Notice tone="error">{error}</Notice>
              <Notice tone="warning">{speechError}</Notice>
              {mode === "voice" && (
                <div className="voice-zone">
                  <span className="voice-orb">
                    <Icon name="mic" size={32} />
                  </span>
                  <h3>
                    {t(
                      "Speak naturally. We’re listening.",
                      "आराम से अपनी समस्या बताएं।",
                    )}
                  </h3>
                  <p>
                    {t(
                      "Record up to 60 seconds, then review the transcript.",
                      "60 सेकंड तक रिकॉर्ड करें, फिर लिखे हुए संदेश की पुष्टि करें।",
                    )}
                  </p>
                  <label className="field-label" htmlFor="dialect">
                    {t("Spoken language", "बोली / भाषा")}
                  </label>
                  <select
                    id="dialect"
                    value={dialect}
                    onChange={(e) => setDialect(e.target.value)}
                  >
                    <option value="hi">हिन्दी · Hindi</option>
                    <option value="awadhi">अवधी · Awadhi</option>
                    <option value="bhojpuri">भोजपुरी · Bhojpuri (trial)</option>
                    <option value="hinglish">Hinglish</option>
                    <option value="en">English</option>
                  </select>
                  <VoiceRecorder disabled={busy} onRecorded={audio} />
                  {["awadhi", "bhojpuri"].includes(dialect) && (
                    <small>
                      {t(
                        dialect === "bhojpuri"
                          ? "Bhojpuri is a regional-language trial using the Hindi speech pathway. Please check and correct the transcript."
                          : "Awadhi accuracy is being evaluated. Please check the transcript carefully.",
                        dialect === "bhojpuri"
                          ? "भोजपुरी अभी परीक्षण में है और हिन्दी आवाज़ सेवा का उपयोग होता है। कृपया लिखे संदेश की जांच और सुधार करें।"
                          : "अवधी की सटीकता का मूल्यांकन जारी है। कृपया संदेश जांचें।",
                      )}
                    </small>
                  )}
                </div>
              )}
              {mode === "photo" && (
                <div className="photo-zone">
                  {preview ? (
                    <div className="photo-draft">
                      <img
                        src={preview}
                        alt={t("Selected infrastructure photo", "चुनी हुई फोटो")}
                      />
                      <button
                        className="text-btn"
                        disabled={busy}
                        onClick={() => {
                          setPhoto(null);
                          setPreview("");
                          setDraft(null);
                        }}
                      >
                        {t("Remove photo", "फोटो हटाएं")}
                      </button>
                    </div>
                  ) : (
                    <label className="upload-zone">
                      <Icon name="image" size={30} />
                      <strong>
                        {t("Add a photo of the problem", "समस्या की फोटो जोड़ें")}
                      </strong>
                      <span>JPEG / PNG · {t("Up to 5 MB", "5 MB तक")}</span>
                      <input
                        type="file"
                        accept="image/jpeg,image/png"
                        onChange={changePhoto}
                      />
                    </label>
                  )}
                  <p className="caption">
                    {t(
                      "Photograph the public infrastructure. Avoid faces and personal documents.",
                      "सार्वजनिक सुविधा की फोटो लें। चेहरे और निजी दस्तावेज़ शामिल न करें।",
                    )}
                  </p>
                  {photo && !draft && (
                    <button
                      className="btn btn-outline"
                      disabled={busy}
                      onClick={analyze}
                    >
                      <Icon name="image" />
                      {t("Create a complaint draft", "शिकायत का मसौदा बनाएं")}
                    </button>
                  )}
                  {draft && (
                    <Notice>
                      <strong>
                        {t(
                          "AI observations — please confirm",
                          "एआई का अवलोकन — पुष्टि करें",
                        )}
                      </strong>
                      <ul>
                        {draft.observations.map((item, i) => (
                          <li key={i}>{item}</li>
                        ))}
                      </ul>
                      {draft.uncertainty}
                    </Notice>
                  )}
                </div>
              )}
              <label className="field-label" htmlFor="complaint-text">
                {transcript
                  ? t("Review your transcript", "लिखे गए संदेश की पुष्टि करें")
                  : session
                    ? t("Your reply", "आपका जवाब")
                    : t("What needs attention?", "क्या समस्या है?")}
              </label>
              <textarea
                id="complaint-text"
                rows={5}
                maxLength={10000}
                placeholder={t(
                  "For example: There’s no water supply in Govind Nagar, B Block, since yesterday morning…",
                  "जैसे: गोविंद नगर बी ब्लॉक में कल सुबह से पानी नहीं आ रहा है…",
                )}
                value={text}
                onChange={(e) => {
                  setText(e.target.value);
                  setLocationResult(null);
                  if (!session) clearSuggestedLocation();
                }}
                disabled={busy}
              />
              <div className="composer-hint">
                <span>
                  {t(
                    "Include where it is, when it started, and any safety risks.",
                    "स्थान, समस्या कब से है और खतरे के बारे में बताएं।",
                  )}
                </span>
                <span>{text.length.toLocaleString()}/10,000</span>
              </div>
              {lat == null && !confirmedLocation && (
                <Notice>
                  {t(
                    "Include the location in your message and continue. We’ll ask you to confirm the issue location before creating your ticket.",
                    "अपने संदेश में स्थान बताकर आगे बढ़ें। टिकट बनाने से पहले हम समस्या के स्थान की पुष्टि मांगेंगे।",
                  )}
                </Notice>
              )}
              {locationResult && !locationResult.candidates?.length && (
                <Notice tone="warning">{locationResult.message}</Notice>
              )}
              {confirmedLocation && (
                <Notice>
                  <strong>
                    {t("Selected issue location", "समस्या का चुना हुआ स्थान")}
                  </strong>
                  <p>
                    {confirmedLocation.label ||
                      `${lat?.toFixed(5)}, ${lng?.toFixed(5)}`}
                  </p>
                  {confirmedLocation.source === "confirmed_geocoder" && (
                    <small>
                      {t(
                        "Approximate map match. Move the pin if you know the exact spot.",
                        "यह अनुमानित स्थान है। सटीक स्थान पता हो तो पिन सुधारें।",
                      )}
                    </small>
                  )}
                  {confirmedLocation.source === "confirmed_text" && (
                    <small>{t(
                      "Written address confirmed. Its exact map position is unverified.",
                      "लिखित पता पुष्ट है। नक्शे पर सटीक स्थान सत्यापित नहीं है।",
                    )}</small>
                  )}
                  <button
                    className="text-btn"
                    disabled={busy}
                    onClick={() => {
                      setLat(null);
                      setLng(null);
                      setConfirmedLocation(null);
                      setLocationResult(null);
                    }}
                  >
                    {t("Find a different location", "दूसरा स्थान खोजें")}
                  </button>
                </Notice>
              )}
              {
                <div className="location-fields">
                  <div>
                    <label htmlFor="district" className="field-label">
                      {t("District", "जिला")}
                    </label>
                    <input
                      id="district"
                      value={district}
                      disabled={busy}
                      onChange={(e) => {
                        setDistrict(e.target.value);
                        clearSuggestedLocation();
                      }}
                      maxLength={100}
                      placeholder="Kanpur Nagar"
                    />
                  </div>
                  <div>
                    <label htmlFor="address" className="field-label">
                      {t("Area or landmark", "इलाका या पहचान")}
                    </label>
                    <input
                      id="address"
                      value={address}
                      disabled={busy}
                      onChange={(e) => {
                        setAddress(e.target.value);
                        clearSuggestedLocation();
                      }}
                      placeholder={t(
                        "Street, block, or nearby landmark",
                        "सड़क, ब्लॉक या नजदीकी पहचान",
                      )}
                    />
                  </div>
                  <button className="text-btn" onClick={() => setMap(!map)}>
                    <Icon name="pin" size={17} />
                    {map
                      ? t("Hide map", "नक्शा छुपाएं")
                      : t(
                          "Choose issue location on map",
                          "नक्शे पर समस्या का स्थान चुनें",
                        )}
                  </button>
                  {map && (
                    <div className="full-width">
                      <MapPinPicker
                        lat={lat}
                        lng={lng}
                        onChange={(a, b) => {
                          setLat(a);
                          setLng(b);
                          setConfirmedLocation({
                            source: "user_pin",
                            precision: "pin",
                            label: address,
                          });
                          setLocationResult(null);
                        }}
                        locationText={address}
                        onLocationTextChange={(value) => {
                          setAddress(value);
                          clearSuggestedLocation();
                        }}
                      />
                    </div>
                  )}
                </div>
              }
              <div className="composer-footer">
                <button
                  className="text-btn"
                  onClick={() => {
                    stopSpeech();
                    setMuted(!muted);
                  }}
                >
                  <Icon name="volume" size={17} />
                  {muted
                    ? t("Voice muted", "आवाज़ बंद")
                    : t("Spoken replies on", "आवाज़ चालू")}
                </button>
                <button
                  className="btn btn-primary"
                  disabled={
                    busy ||
                    (!text.trim() && !(session && (confirmedLocation?.source === "confirmed_text" || (lat != null && lng != null)))) ||
                    Boolean(locationResult?.candidates?.length)
                  }
                  onClick={send}
                >
                  {busy ? (
                    <>
                      <span className="spinner" />
                      {t("Processing…", "प्रक्रिया जारी…")}
                    </>
                  ) : (
                    <>
                      <Icon name="check" size={18} />
                      {locationResult?.candidates?.length
                        ? t("Choose a location above", "ऊपर स्थान चुनें")
                        : transcript
                          ? t("Confirm & continue", "पुष्टि करके आगे बढ़ें")
                          : t("Continue", "आगे बढ़ें")}
                    </>
                  )}
                </button>
              </div>
              <div className="privacy-strip">
                <Icon name="shield" size={16} />
                {t(
                  "Personal details in your text are masked before AI analysis.",
                  "एआई विश्लेषण से पहले संदेश में निजी जानकारी छुपाई जाती है।",
                )}
              </div>
            </section>
          )}
        </div>
        <aside className="citizen-aside">
          <section className="info-card">
            <Badge tone="green">
              {t("SIMPLE. ACCESSIBLE. ACCOUNTABLE.", "सरल। सुलभ। जवाबदेह।")}
            </Badge>
            <h2>
              {t(
                "One complaint.\nA clear path forward.",
                "एक शिकायत।\nसमाधान की साफ़ राह।",
              )}
            </h2>
            <p>
              {t(
                "From your first message to the final confirmation, stay informed at every step.",
                "पहले संदेश से अंतिम पुष्टि तक, हर कदम की जानकारी पाएं।",
              )}
            </p>
            <ol className="process-list">
              {[
                [
                  "file",
                  t("Tell us the issue", "समस्या बताएं"),
                  t("Type, speak, or share a photo.", "लिखें, बोलें या फोटो भेजें।"),
                ],
                [
                  "layers",
                  t("Reach the right desk", "सही विभाग तक पहुंचें"),
                  t(
                    "Each issue is classified and routed.",
                    "हर समस्या को वर्गीकृत करके भेजा जाता है।",
                  ),
                ],
                [
                  "clock",
                  t("Follow the progress", "प्रगति देखें"),
                  t(
                    "See updates and the service time target.",
                    "अपडेट और सेवा का समय लक्ष्य देखें।",
                  ),
                ],
                [
                  "check",
                  t("Confirm the resolution", "समाधान की पुष्टि करें"),
                  t(
                    "Tell us whether the issue is resolved.",
                    "बताएं कि समस्या हल हुई या नहीं।",
                  ),
                ],
              ].map(([icon, title, description]) => (
                <li key={icon}>
                  <span>
                    <Icon name={icon} size={18} />
                  </span>
                  <div>
                    <strong>{title}</strong>
                    <p>{description}</p>
                  </div>
                </li>
              ))}
            </ol>
          </section>
          <section className="aside-note">
            <Icon name="people" />
            <div>
              <strong>
                {t(
                  "Human judgment stays in the loop",
                  "अधिकारी की समीक्षा शामिल है",
                )}
              </strong>
              <p>
                {t(
                  "Uncertain classifications are sent for officer review. AI suggestions can be corrected.",
                  "अनिश्चित मामलों की अधिकारी समीक्षा करते हैं। एआई सुझाव सुधारे जा सकते हैं।",
                )}
              </p>
            </div>
          </section>
        </aside>
      </div>
    </>
  );
}
