import { useCallback, useEffect, useRef, useState } from "react";

/**
 * M4 voice (AI-012, AI-013): talk to the assistant and hear its answers, all in the browser.
 *
 *  - Speech → text uses the browser's own speech recognition. The words land in the message box for the person to
 *    check and send; nothing is sent on its own. Zoiko HR never receives or stores audio.
 *  - Answers are read aloud by the browser's speech synthesis; they can be paused, resumed or stopped at any time.
 *  - The microphone is never always-on: it listens for one question and stops after a pause, or when tapped again.
 *  - It is the same conversation either way: a spoken question is just text the person did not type.
 */

const Recognition = typeof window !== "undefined" ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null;
const synth = typeof window !== "undefined" ? window.speechSynthesis : null;

export const voiceInputSupported = Boolean(Recognition);
export const readAloudSupported = Boolean(synth && typeof window.SpeechSynthesisUtterance !== "undefined");

function speechLanguage() {
  return document.documentElement.lang || navigator.language || "en-GB";
}

const MIC_ERRORS = {
  "not-allowed": "Microphone access is blocked. Allow it in your browser's site settings to use voice.",
  "service-not-allowed": "Microphone access is blocked. Allow it in your browser's site settings to use voice.",
  "audio-capture": "No microphone was found.",
  network: "Voice input needs an internet connection. You can type your question instead.",
};

/** Plain words for speaking: no markdown marks, links read by their label, list bullets dropped. */
export function speakableText(text) {
  return (text || "")
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/[*_`#>]+/g, "")
    .replace(/^\s*[-•]\s+/gm, "")
    .replace(/\s*→\s*/g, ", then ")
    .replace(/\s+\n/g, "\n")
    .trim();
}

export function useVoiceInput({ onText }) {
  const [listening, setListening] = useState(false);
  const [error, setError] = useState(null);
  const recRef = useRef(null);
  const baseRef = useRef("");
  const onTextRef = useRef(onText);
  onTextRef.current = onText;

  const stop = useCallback(() => {
    recRef.current?.stop();
  }, []);

  /** Start listening; `existing` is whatever is already typed, which the spoken words are added to. */
  const start = useCallback((existing = "") => {
    if (!Recognition || recRef.current) return;
    setError(null);
    const rec = new Recognition();
    rec.lang = speechLanguage();
    rec.interimResults = true;
    rec.continuous = false;                 // one question, then it stops by itself after a pause
    rec.maxAlternatives = 1;
    baseRef.current = existing ? `${existing.trimEnd()} ` : "";
    rec.onresult = (event) => {
      let spoken = "";
      for (let i = 0; i < event.results.length; i += 1) spoken += event.results[i][0].transcript;
      onTextRef.current?.(baseRef.current + spoken.trimStart());
    };
    rec.onerror = (event) => {
      if (event.error !== "no-speech" && event.error !== "aborted") {
        setError(MIC_ERRORS[event.error] || "Voice input stopped. You can try again or type your question.");
      }
    };
    rec.onend = () => {
      recRef.current = null;
      setListening(false);
    };
    recRef.current = rec;
    try {
      rec.start();
      setListening(true);
    } catch {
      recRef.current = null;
      setListening(false);
    }
  }, []);

  useEffect(() => () => recRef.current?.abort(), []);

  return { supported: voiceInputSupported, listening, error, clearError: () => setError(null), start, stop };
}

/** One answer read aloud at a time, across the whole assistant panel. */
export function useReadAloud() {
  const [speakingId, setSpeakingId] = useState(null);
  const [paused, setPaused] = useState(false);

  const stop = useCallback(() => {
    if (!synth) return;
    synth.cancel();
    setSpeakingId(null);
    setPaused(false);
  }, []);

  const speak = useCallback((id, text) => {
    if (!synth) return;
    synth.cancel();
    const words = speakableText(text);
    if (!words) return;
    const utterance = new window.SpeechSynthesisUtterance(words);
    utterance.lang = speechLanguage();
    utterance.onend = () => { setSpeakingId((cur) => (cur === id ? null : cur)); setPaused(false); };
    utterance.onerror = utterance.onend;
    setSpeakingId(id);
    setPaused(false);
    synth.speak(utterance);
  }, []);

  const pause = useCallback(() => { synth?.pause(); setPaused(true); }, []);
  const resume = useCallback(() => { synth?.resume(); setPaused(false); }, []);

  useEffect(() => () => synth?.cancel(), []);

  return { supported: readAloudSupported, speakingId, paused, speak, pause, resume, stop };
}
