import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";

export default function useSpeech() {
  const playback = useRef({ generation: 0 });
  const [speechError, setSpeechError] = useState("");

  const stopSpeech = useCallback(() => {
    const current = playback.current;
    current.generation += 1;
    current.controller?.abort();
    if (current.audio) {
      current.audio.onended = null;
      current.audio.onerror = null;
      current.audio.pause();
      current.audio.removeAttribute("src");
    }
    if (current.url) URL.revokeObjectURL(current.url);
    current.audio = null;
    current.url = null;
    current.controller = null;
  }, []);

  useEffect(() => stopSpeech, [stopSpeech]);

  const speakText = useCallback(
    async (text, language, muted = false) => {
      stopSpeech();
      setSpeechError("");
      if (muted || !text) return;
      const current = playback.current;
      const generation = current.generation;
      const controller = new AbortController();
      current.controller = controller;
      try {
        const blob = await api.synthesizeSpeech(
          text,
          language,
          controller.signal,
        );
        if (generation !== current.generation) return;
        current.url = URL.createObjectURL(blob);
        current.audio = new Audio(current.url);
        current.audio.onended = stopSpeech;
        current.audio.onerror = () => {
          setSpeechError(
            "Unable to play the spoken reply. Please try Listen again.",
          );
          stopSpeech();
        };
        await current.audio.play();
      } catch (error) {
        if (generation !== current.generation) return;
        setSpeechError(
          error.name === "NotAllowedError"
            ? "Tap Listen beside the reply to play its audio."
            : error.message,
        );
        stopSpeech();
      }
    },
    [stopSpeech],
  );

  return { speakText, stopSpeech, speechError };
}
