import { useCallback, useEffect, useRef, useState } from "react";
import { transcribeSpeech } from "../../../service/assistantService";

/**
 * D10 voice.
 *
 *  - Speech to text is cloud transcription (product decision 2026-12-11; the browser's on-device recognizer was too
 *    inaccurate): the browser records one dictation and sends it once to the Copilot's speech model (Whisper), which
 *    returns the words. Zoiko HR never stores the recording. The text goes into the message box; nothing is ever sent
 *    to the chat on its own: Send is always the person's own action.
 *  - One dictation at a time, up to the session limit. Stop transcribes what was said; Cancel discards the recording
 *    (nothing is uploaded) and restores what was typed before. A recording with no speech in it is not uploaded.
 *  - Read aloud uses only a voice that runs on the device (SpeechSynthesisVoice.localService); with none, read aloud
 *    is unavailable. Only on request, one answer at a time, never automatically.
 */

const synth = typeof window !== "undefined" ? window.speechSynthesis : null;

export function speechLanguage() {
  return (typeof document !== "undefined" && document.documentElement.lang) || (typeof navigator !== "undefined" && navigator.language) || "en-GB";
}

/** Can this browser record the microphone (getUserMedia + MediaRecorder on a secure page)? */
export function recordingSupported() {
  if (typeof window === "undefined" || typeof navigator === "undefined") return false;
  return Boolean(navigator.mediaDevices?.getUserMedia && window.MediaRecorder && window.isSecureContext !== false);
}

/** The best recording format this browser offers (Opus in WebM first; Safari records MP4). */
export function recordingType() {
  const R = typeof window !== "undefined" ? window.MediaRecorder : null;
  if (!R?.isTypeSupported) return "";
  return ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"].find((t) => R.isTypeSupported(t)) || "";
}

const MESSAGES = {
  unsupported: "This browser cannot record the microphone. You can keep typing.",
  NotAllowedError: "Microphone access is blocked. Allow it in your browser's site settings to use voice.",
  SecurityError: "Microphone access is blocked. Allow it in your browser's site settings to use voice.",
  NotFoundError: "No microphone was found.",
  NotReadableError: "The microphone is being used by another app. Close it and try again.",
  silence: "I didn't hear anything. Try again, a little closer to the microphone.",
  no_words: "I couldn't make out any words. Try again, or type your question.",
  generic: "Voice input stopped. You can try again or type your question.",
};

function serverMessage(e) {
  const code = e?.data?.code || e?.code;
  if (code === "NO_SPEECH") return MESSAGES.silence;
  return e?.data?.detail || e?.message || MESSAGES.generic;
}

// Speech detection on the live signal: enough frames clearly above the room's noise means someone spoke.
const SPEECH_LEVEL = 0.02;
const SPEECH_FRAMES = 4;

/**
 * status: idle → starting → listening → stopping → transcribing → idle.
 * "listening" only after the recorder has actually started capturing. `level` (0..1) and `elapsed` (seconds) drive
 * the recording indicator.
 */
export function useVoiceInput({ onText, sessionLimitSeconds = 120, transcribe = transcribeSpeech }) {
  const [status, setStatus] = useState("idle");
  const [error, setError] = useState(null);
  const [level, setLevel] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const sessionRef = useRef(0);           // a newer session (or cancel) makes every older callback a no-op
  const recRef = useRef(null);            // { recorder, stream, audioCtx, chunks, heard, timers, controller }
  const typedRef = useRef("");            // what was in the box before this dictation (restored by Cancel)
  const onTextRef = useRef(onText);
  onTextRef.current = onText;
  const transcribeRef = useRef(transcribe);
  transcribeRef.current = transcribe;

  const release = (r) => {
    if (!r) return;
    (r.timers || []).forEach((t) => clearInterval(t));
    if (r.limit) clearTimeout(r.limit);
    try { r.stream?.getTracks().forEach((t) => t.stop()); } catch { /* already stopped */ }
    try { r.audioCtx?.close(); } catch { /* already closed */ }
  };

  const abort = useCallback(() => {
    sessionRef.current += 1;
    const r = recRef.current;
    recRef.current = null;
    if (r) {
      r.discard = true;
      try { r.controller?.abort(); } catch { /* nothing in flight */ }
      try { if (r.recorder?.state !== "inactive") r.recorder.stop(); } catch { /* already stopped */ }
      release(r);
    }
    setLevel(0);
    setElapsed(0);
    setStatus("idle");
  }, []);

  /** Finish recording and turn it into text (only while recording). */
  const stop = useCallback(() => {
    const r = recRef.current;
    if (!r || r.recorder?.state !== "recording") return;
    setStatus("stopping");
    try { r.recorder.stop(); } catch { abort(); }
  }, [abort]);

  /** Discard this dictation only: nothing is uploaded, and what was typed before comes back. */
  const cancel = useCallback(() => {
    const typed = typedRef.current;
    abort();
    onTextRef.current?.(typed, { cancelled: true });
  }, [abort]);

  /** Start a dictation added to `existing` (what is already typed). */
  const start = useCallback(async (existing = "") => {
    if (recRef.current || status !== "idle") return;
    setError(null);
    if (!recordingSupported()) { setError(MESSAGES.unsupported); return; }
    const session = sessionRef.current + 1;
    sessionRef.current = session;
    const live = () => sessionRef.current === session;
    typedRef.current = existing;
    setStatus("starting");
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
    } catch (e) {
      if (live()) { setError(MESSAGES[e?.name] || MESSAGES.generic); setStatus("idle"); }
      return;
    }
    if (!live()) { stream.getTracks().forEach((t) => t.stop()); return; }

    const type = recordingType();
    let recorder;
    try {
      recorder = new window.MediaRecorder(stream, type ? { mimeType: type, audioBitsPerSecond: 48000 } : undefined);
    } catch {
      stream.getTracks().forEach((t) => t.stop());
      setError(MESSAGES.unsupported);
      setStatus("idle");
      return;
    }
    const r = { recorder, stream, chunks: [], heard: 0, timers: [], discard: false, controller: null };
    recRef.current = r;

    // the live level, for the indicator and to know whether anyone spoke
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (Ctx) {
        r.audioCtx = new Ctx();
        const analyser = r.audioCtx.createAnalyser();
        analyser.fftSize = 1024;
        r.audioCtx.createMediaStreamSource(stream).connect(analyser);
        const buf = new Float32Array(analyser.fftSize);
        r.timers.push(setInterval(() => {
          analyser.getFloatTimeDomainData(buf);
          let sum = 0;
          for (let i = 0; i < buf.length; i += 1) sum += buf[i] * buf[i];
          const rms = Math.sqrt(sum / buf.length);
          if (rms > SPEECH_LEVEL) r.heard += 1;
          if (live()) setLevel(Math.min(1, rms * 8));
        }, 100));
      } else {
        r.heard = SPEECH_FRAMES;                      // cannot measure: let the server decide
      }
    } catch {
      r.heard = SPEECH_FRAMES;
    }

    const began = Date.now();
    r.timers.push(setInterval(() => { if (live()) setElapsed(Math.floor((Date.now() - began) / 1000)); }, 250));
    r.limit = setTimeout(() => { if (live()) stop(); }, sessionLimitSeconds * 1000);

    recorder.ondataavailable = (ev) => { if (ev.data && ev.data.size) r.chunks.push(ev.data); };
    recorder.onstart = () => { if (live()) setStatus("listening"); };
    recorder.onerror = () => { if (live()) { setError(MESSAGES.generic); abort(); } };
    recorder.onstop = async () => {
      release(r);
      if (r.discard || !live()) return;
      setLevel(0);
      if (r.heard < SPEECH_FRAMES) { recRef.current = null; setError(MESSAGES.silence); setStatus("idle"); return; }
      const blob = new Blob(r.chunks, { type: recorder.mimeType || type || "audio/webm" });
      r.chunks = [];
      setStatus("transcribing");
      r.controller = typeof AbortController !== "undefined" ? new AbortController() : null;
      try {
        const out = await transcribeRef.current(blob, speechLanguage(), r.controller?.signal);
        if (!live()) return;                         // cancelled or a newer dictation meanwhile: ignore the late text
        const words = (out?.text || "").trim();
        if (words) {
          const base = typedRef.current ? `${typedRef.current.trimEnd()} ` : "";
          onTextRef.current?.(base + words, { cancelled: false });
        } else {
          setError(MESSAGES.no_words);
        }
      } catch (e) {
        if (live()) setError(serverMessage(e));
      } finally {
        if (live()) { recRef.current = null; setElapsed(0); setStatus("idle"); }
      }
    };
    try {
      recorder.start(250);
    } catch {
      abort();
      setError(MESSAGES.generic);
    }
  }, [status, sessionLimitSeconds, stop, abort]);

  // Leaving the page, hiding the tab or unmounting ends the dictation; nothing is uploaded and late text is ignored.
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
    supported: recordingSupported(),
    status,
    active: status !== "idle",
    listening: status === "listening",
    transcribing: status === "transcribing",
    level,
    elapsed,
    error,
    clearError: () => setError(null),
    start, stop, cancel, abort,
    installAndStart: () => {},                       // no language packs with cloud transcription
    declineDownload: () => {},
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
