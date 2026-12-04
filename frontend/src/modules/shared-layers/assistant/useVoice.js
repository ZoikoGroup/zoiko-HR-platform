import { useCallback, useEffect, useRef, useState } from "react";

/**
 * D10 voice (Engineering Directive pp. 2-4; Implementation spec IMP-03/IMP-04): on-device only, never in the cloud.
 *
 *  - Speech to text runs only where the browser can recognise speech ON THE DEVICE (SpeechRecognition with
 *    processLocally = true, checked with SpeechRecognition.available()). Where it cannot, voice input is unavailable and
 *    the person types: there is never a silent switch to the browser's cloud recognition.
 *  - One dictation at a time, stopped by the person, by the browser after a pause, or after the session limit (60 s).
 *    Stop keeps the words; Cancel discards this dictation and restores what was typed before. Nothing is ever sent on
 *    its own: Send is always the person's own action.
 *  - Read aloud uses only a voice that runs on the device (SpeechSynthesisVoice.localService); with none, read aloud
 *    is unavailable. Only on request, one answer at a time, never automatically.
 *  - Zoiko HR never receives, records or stores audio. Only the text the person sends reaches the server.
 */

const Recognition = typeof window !== "undefined" ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null;
const synth = typeof window !== "undefined" ? window.speechSynthesis : null;

export function speechLanguage() {
  return (typeof document !== "undefined" && document.documentElement.lang) || (typeof navigator !== "undefined" && navigator.language) || "en-GB";
}

/** Can this browser recognise speech on the device at all (the API exists in a secure page)? */
export const localRecognitionApi = Boolean(
  Recognition && typeof Recognition.available === "function" && (typeof window === "undefined" || window.isSecureContext !== false),
);

/**
 * "available" | "downloadable" | "downloading" | "unavailable" | "unsupported" for on-device recognition of `lang`.
 * Anything but "available" means no dictation now; "downloadable" may be installed after the person chooses to.
 */
export async function checkLocalRecognition(lang = speechLanguage()) {
  if (!localRecognitionApi) return "unsupported";
  try {
    const status = await Recognition.available({ langs: [lang], processLocally: true });
    return ["available", "downloadable", "downloading", "unavailable"].includes(status) ? status : "unavailable";
  } catch {
    return "unavailable";
  }
}

const MESSAGES = {
  unsupported: "Voice input needs on-device speech recognition, which this browser does not offer. You can keep typing.",
  unavailable: "On-device speech recognition is not available for your language in this browser. You can keep typing.",
  download_failed: "The on-device speech pack could not be installed. You can keep typing.",
  "not-allowed": "Microphone access is blocked. Allow it in your browser's site settings to use voice.",
  "service-not-allowed": "Microphone access is blocked. Allow it in your browser's site settings to use voice.",
  "audio-capture": "No microphone was found.",
  "language-not-supported": "On-device speech recognition is not available for your language in this browser. You can keep typing.",
  generic: "Voice input stopped. You can try again or type your question.",
};

/**
 * status: idle → checking → (needs-download → downloading) → starting → listening → stopping → idle.
 * "starting" means the browser has not yet confirmed the microphone is capturing; "listening" only after it has.
 */
export function useVoiceInput({ onText, sessionLimitSeconds = 60 }) {
  const [status, setStatus] = useState("idle");
  const [error, setError] = useState(null);
  const recRef = useRef(null);
  const sessionRef = useRef(0);           // a newer session (or cancel) makes every older callback a no-op
  const timerRef = useRef(null);
  const typedRef = useRef("");            // what was in the box before this dictation (restored by Cancel)
  const onTextRef = useRef(onText);
  onTextRef.current = onText;

  const clearTimer = () => { if (timerRef.current) { clearTimeout(timerRef.current); timerRef.current = null; } };

  const abort = useCallback(() => {
    sessionRef.current += 1;
    clearTimer();
    const rec = recRef.current;
    recRef.current = null;
    try { rec?.abort(); } catch { /* already ended */ }
    setStatus("idle");
  }, []);

  /** Finish: keep the words heard so far (the browser finalises the last phrase). */
  const stop = useCallback(() => {
    if (!recRef.current) { abort(); return; }
    setStatus("stopping");
    clearTimer();
    try { recRef.current.stop(); } catch { abort(); }
  }, [abort]);

  /** Discard this dictation only: what was typed before it comes back. */
  const cancel = useCallback(() => {
    const typed = typedRef.current;
    abort();
    onTextRef.current?.(typed, { cancelled: true });
  }, [abort]);

  const begin = useCallback((existing) => {
    const session = sessionRef.current + 1;
    sessionRef.current = session;
    const live = () => sessionRef.current === session;
    const rec = new Recognition();
    rec.processLocally = true;
    if (rec.processLocally !== true) {               // the browser would not promise on-device: never fall back
      setError(MESSAGES.unsupported);
      setStatus("idle");
      return;
    }
    rec.lang = speechLanguage();
    rec.interimResults = true;
    rec.continuous = false;                          // one dictation; no auto-restart, no wake word
    rec.maxAlternatives = 1;
    typedRef.current = existing;
    const base = existing ? `${existing.trimEnd()} ` : "";
    rec.onaudiostart = () => { if (live()) setStatus("listening"); };
    rec.onresult = (event) => {
      if (!live()) return;
      let spoken = "";
      for (let i = 0; i < event.results.length; i += 1) spoken += event.results[i][0].transcript;
      onTextRef.current?.(base + spoken.trimStart(), { cancelled: false });
    };
    rec.onerror = (event) => {
      if (!live()) return;
      if (event.error !== "no-speech" && event.error !== "aborted") setError(MESSAGES[event.error] || MESSAGES.generic);
    };
    rec.onend = () => {
      if (!live()) return;
      clearTimer();
      recRef.current = null;
      setStatus("idle");
    };
    recRef.current = rec;
    try {
      rec.start();
      setStatus("starting");
      timerRef.current = setTimeout(() => { if (live()) stop(); }, sessionLimitSeconds * 1000);
    } catch {
      recRef.current = null;
      setError(MESSAGES.generic);
      setStatus("idle");
    }
  }, [sessionLimitSeconds, stop]);

  /** Start a dictation added to `existing` (what is already typed). Checks on-device support every time. */
  const start = useCallback(async (existing = "") => {
    if (recRef.current || status !== "idle") return;
    setError(null);
    setStatus("checking");
    const session = sessionRef.current;
    const local = await checkLocalRecognition();
    if (sessionRef.current !== session) return;      // cancelled meanwhile
    if (local === "downloadable") { typedRef.current = existing; setStatus("needs-download"); return; }
    if (local !== "available") { setError(MESSAGES[local] || MESSAGES.unavailable); setStatus("idle"); return; }
    begin(existing);
  }, [status, begin]);

  /** The person chose to install the on-device speech pack (only offered when the browser says it can). */
  const installAndStart = useCallback(async () => {
    setStatus("downloading");
    const session = sessionRef.current;
    let ok = false;
    try { ok = Boolean(await Recognition.install({ langs: [speechLanguage()], processLocally: true })); } catch { ok = false; }
    if (sessionRef.current !== session) return;
    if (!ok || (await checkLocalRecognition()) !== "available") { setError(MESSAGES.download_failed); setStatus("idle"); return; }
    begin(typedRef.current);
  }, [begin]);

  // Leaving the page, hiding the tab or unmounting ends the dictation; late results are ignored.
  useEffect(() => {
    const onHide = () => { if (document.visibilityState === "hidden") abort(); };
    document.addEventListener("visibilitychange", onHide);
    window.addEventListener("pagehide", abort);
    return () => {
      document.removeEventListener("visibilitychange", onHide);
      window.removeEventListener("pagehide", abort);
      abort();
    };
  }, [abort]);

  return {
    supported: localRecognitionApi,
    status,
    active: !["idle", "needs-download"].includes(status),
    listening: status === "listening",
    error,
    clearError: () => setError(null),
    start, stop, cancel, abort, installAndStart,
    declineDownload: () => setStatus("idle"),
  };
}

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

/** The on-device voice for `lang` (exact locale first, then the same language), or null: never a remote voice. */
export function localVoiceFor(voices, lang = speechLanguage()) {
  const want = (lang || "").toLowerCase().replace("_", "-");
  const base = want.split("-")[0];
  const local = (voices || []).filter((v) => v && v.localService === true);
  return local.find((v) => (v.lang || "").toLowerCase().replace("_", "-") === want)
    || local.find((v) => (v.lang || "").toLowerCase().replace("_", "-").split("-")[0] === base)
    || null;
}

/** One answer read aloud at a time, across the whole assistant panel, with an on-device voice only. */
export function useReadAloud() {
  const [voice, setVoice] = useState(() => (synth ? localVoiceFor(synth.getVoices()) : null));
  const [speakingId, setSpeakingId] = useState(null);
  const [paused, setPaused] = useState(false);
  const sessionRef = useRef(0);

  useEffect(() => {
    if (!synth) return undefined;
    const pick = () => setVoice(localVoiceFor(synth.getVoices()));
    pick();
    synth.addEventListener?.("voiceschanged", pick);
    return () => synth.removeEventListener?.("voiceschanged", pick);
  }, []);

  const stop = useCallback(() => {
    sessionRef.current += 1;
    synth?.cancel();
    setSpeakingId(null);
    setPaused(false);
  }, []);

  const speak = useCallback((id, text) => {
    if (!synth || !voice) return;                     // no on-device voice: nothing is spoken
    stop();
    const words = speakableText(text);
    if (!words) return;
    const session = sessionRef.current;
    const utterance = new window.SpeechSynthesisUtterance(words);
    utterance.voice = voice;
    utterance.lang = voice.lang;
    utterance.onend = () => { if (sessionRef.current === session) { setSpeakingId(null); setPaused(false); } };
    utterance.onerror = utterance.onend;
    setSpeakingId(id);
    synth.speak(utterance);
  }, [voice, stop]);

  const pause = useCallback(() => { synth?.pause(); setPaused(true); }, []);
  const resume = useCallback(() => { synth?.resume(); setPaused(false); }, []);

  useEffect(() => {
    const onHide = () => { if (document.visibilityState === "hidden") stop(); };
    document.addEventListener("visibilitychange", onHide);
    return () => { document.removeEventListener("visibilitychange", onHide); synth?.cancel(); };
  }, [stop]);

  return { supported: Boolean(synth && voice), speakingId, paused, speak, pause, resume, stop };
}
