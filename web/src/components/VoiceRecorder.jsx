import { useEffect, useRef, useState } from "react";
import { useLang } from "../context/LangContext";

export default function VoiceRecorder({ disabled, onRecorded }) {
  const { t } = useLang();
  const [recording, setRecording] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [error, setError] = useState("");
  const recorderRef = useRef(null);
  const chunksRef = useRef([]);
  const timerRef = useRef(null);
  const streamRef = useRef(null);

  const micSupported =
    typeof navigator !== "undefined" &&
    !!navigator.mediaDevices?.getUserMedia &&
    typeof MediaRecorder !== "undefined";

  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
      if (recorderRef.current && recorderRef.current.state === "recording") {
        recorderRef.current.onstop = null;
        recorderRef.current.stop();
      }
      streamRef.current?.getTracks().forEach((track) => track.stop());
    };
  }, []);

  const startRecording = async () => {
    setError("");
    if (!micSupported) {
      setError(
        t(
          "Live mic recording requires localhost or HTTPS. You can upload an audio file or type below.",
          "लाइव माइक रिकॉर्डिंग के लिए localhost या HTTPS ज़रूरी है। आप ऑडियो फ़ाइल अपलोड कर सकते हैं या नीचे लिख सकते हैं।",
        ),
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      const mimeType =
        ["audio/webm", "audio/mp4", "audio/ogg"].find((type) =>
          MediaRecorder.isTypeSupported(type),
        ) || "";
      const recorder = mimeType
        ? new MediaRecorder(stream, { mimeType })
        : new MediaRecorder(stream);
      chunksRef.current = [];

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          chunksRef.current.push(ev.data);
        }
      };

      recorder.onstop = () => {
        stream.getTracks().forEach((tr) => tr.stop());
        if (timerRef.current) clearInterval(timerRef.current);
        const actualType = recorder.mimeType || mimeType || "audio/webm";
        const blob = new Blob(chunksRef.current, { type: actualType });
        setRecording(false);
        setSeconds(0);
        if (blob.size > 0) {
          onRecorded(
            blob,
            actualType.includes("mp4")
              ? "recording.m4a"
              : actualType.includes("ogg")
                ? "recording.ogg"
                : "recording.webm",
          );
        }
      };

      recorderRef.current = recorder;
      recorder.start();
      setRecording(true);
      setSeconds(0);
      timerRef.current = setInterval(() => {
        setSeconds((s) => {
          if (s >= 59 && recorder.state === "recording") recorder.stop();
          return s + 1;
        });
      }, 1000);
    } catch {
      setError(
        t(
          "Microphone permission was denied. You can upload an audio file or type below.",
          "माइक्रोफ़ोन की अनुमति नहीं मिली। आप ऑडियो फ़ाइल अपलोड कर सकते हैं या नीचे लिख सकते हैं।",
        ),
      );
    }
  };

  const stopRecording = () => {
    if (recorderRef.current && recorderRef.current.state === "recording") {
      recorderRef.current.stop();
    }
  };

  const handleAudioFile = (e) => {
    const file = e.target.files?.[0];
    if (file) {
      setError("");
      onRecorded(file, file.name);
    }
    e.target.value = "";
  };

  const fmt = (sec) => `00:${String(sec).padStart(2, "0")}`;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "0.4rem" }}>
      {error && (
        <div className="alert alert-warn" style={{ marginBottom: 0 }}>
          {error}
        </div>
      )}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: "0.65rem",
          flexWrap: "wrap",
        }}
      >
        {!recording ? (
          <button
            type="button"
            className="btn btn-saffron"
            disabled={disabled}
            onClick={startRecording}
            title={t("Tap to speak", "बोलने के लिए दबाएं")}
            aria-label={t("Speak complaint", "बोलकर शिकायत दर्ज करें")}
          >
            🎙️ {t("Speak", "बोलें")}
          </button>
        ) : (
          <div
            style={{ display: "flex", alignItems: "center", gap: "0.65rem" }}
          >
            <button
              type="button"
              className="mic-btn recording"
              onClick={stopRecording}
              title={t("Stop recording", "रिकॉर्डिंग रोकें")}
              aria-label={t("Stop recording", "रिकॉर्डिंग रोकें")}
            >
              ⏹
            </button>
            <span className="badge badge-warn">
              {t("Recording", "रिकॉर्डिंग")} {fmt(seconds)} —{" "}
              {t("Tap to send", "भेजने के लिए रोकें")}
            </span>
          </div>
        )}

        <label
          className="btn btn-outline"
          style={{ cursor: "pointer", fontSize: "0.9rem" }}
        >
          🎧 {t("Upload audio", "ऑडियो फ़ाइल")}
          <input
            type="file"
            accept=".webm,.opus,.ogg,.wav,.mp3,.m4a,audio/*"
            style={{ display: "none" }}
            disabled={disabled || recording}
            onChange={handleAudioFile}
          />
        </label>
      </div>
    </div>
  );
}
