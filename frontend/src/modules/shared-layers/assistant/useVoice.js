import { useCallback, useEffect, useRef, useState } from "react";
import { transcribeSpeech } from "../../../service/assistantService";
import { acquireMicLock } from "./micLock";

/**
 * D10 voice.
 *
 *  - Speech to text is cloud transcription (product decision 2026-12-11; the browser's on-device recognizer was too
 *    inaccurate): the browser records the dictation phrase by phrase and sends each phrase once to the Copilot's speech
 *    model (Whisper); the words appear in the box as the person talks. Zoiko HR never stores the recording. The text goes into the message box; nothing is ever sent
 *    to the chat on its own: Send is always the person's own action.
 *  - One dictation at a time, up to the session limit. Stop finishes the last phrase; Cancel removes the dictated words
 *    and restores what was typed before. A phrase with no speech in it is not uploaded.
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
  busy: "Voice is already on in another Zoiko HR tab. Stop it there first, or keep typing.",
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
const SPEECH_FRAMES = 4;          // 100 ms frames: at least 0.4 s of voice before a phrase is worth sending
const PAUSE_MS = 550;             // this much quiet after speech ends a phrase: its words appear in the box
const LONG_PHRASE_MS = 8000;      // a phrase this long is cut at the next short dip, so long sentences still show early
const MAX_PHRASE_MS = 25000;      // ...and never runs longer than this
const IDLE_ROLLOVER_MS = 10000;   // quiet with no speech: start a fresh phrase rather than keep recording silence

/**
 * Live dictation. While the person speaks, each phrase (cut at a natural pause) is sent on its own to the speech model
 * and its words are added to the box straight away, so the text grows as they talk. Phrases are transcribed in order,
 * each with the words before it as context. Stop finishes the last phrase; Cancel removes the dictated words and
 * restores what was typed before; nothing is ever sent to the chat on its own.
 *
 * status: idle → starting → listening → transcribing (finishing the last phrase after Stop) → idle.
 * Without a level meter (no AudioContext) the whole dictation is one phrase, transcribed after Stop.
 */
export function useVoiceInput({ onText, sessionLimitSeconds = 120, transcribe = transcribeSpeech, lockMic = acquireMicLock }) {
  const [status, setStatus] = useState("idle");
  const [error, setError] = useState(null);
  const [level, setLevel] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const sessionRef = useRef(0);           // a newer session (or cancel) makes every older callback a no-op
  const recRef = useRef(null);            // the running dictation (see start)
  const typedRef = useRef("");            // what was in the box before this dictation (restored by Cancel)
  const onTextRef = useRef(onText);
  onTextRef.current = onText;
  const transcribeRef = useRef(transcribe);
  transcribeRef.current = transcribe;
  const lockRef = useRef(lockMic);
  lockRef.current = lockMic;

  const release = (r) => {
    if (!r) return;
    (r.timers || []).forEach((t) => clearInterval(t));
    if (r.limit) clearTimeout(r.limit);
    try { r.stream?.getTracks().forEach((t) => t.stop()); } catch { /* already stopped */ }
    try { r.audioCtx?.close(); } catch { /* already closed */ }
    try { r.unlock?.(); } catch { /* already released */ } // another tab may dictate now
    r.unlock = null;
  };

  /** End the dictation now. Words already in the box stay; anything still being transcribed is dropped. */
  const abort = useCallback(() => {
    sessionRef.current += 1;
    const r = recRef.current;
    recRef.current = null;
    if (r) {
      r.discard = true;
      r.controllers.forEach((c) => { try { c.abort(); } catch { /* done */ } });
      try { if (r.seg?.rec?.state !== "inactive") r.seg.rec.stop(); } catch { /* already stopped */ }
      release(r);
    }
    setLevel(0);
    setElapsed(0);
    setStatus("idle");
  }, []);

  /** Finish: the last phrase is transcribed, then the microphone is released. */
  const stop = useCallback(() => {
    const r = recRef.current;
    if (!r || r.stopping) return;
    r.stopping = true;
    setStatus("transcribing");
    setLevel(0);
    try {
      if (r.seg?.rec?.state === "recording") r.seg.rec.stop();
      else r.finishIfDone();
    } catch { abort(); }
  }, [abort]);

  /** Discard this dictation: the dictated words leave the box and what was typed before comes back. */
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
    // V-14: one dictation across all tabs; without a lock, voice is refused rather than overlapping
    let unlock = null;
    try { unlock = await lockRef.current(); } catch { unlock = null; }
    if (!live()) { unlock?.(); return; }
    if (!unlock) { setError(MESSAGES.busy); setStatus("idle"); return; }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
      });
    } catch (e) {
      unlock();
      if (live()) { setError(MESSAGES[e?.name] || MESSAGES.generic); setStatus("idle"); }
      return;
    }
    if (!live()) { unlock(); stream.getTracks().forEach((t) => t.stop()); return; }

    const type = recordingType();
    const r = {
      stream, timers: [], discard: false, stopping: false, controllers: new Set(), seg: null, measured: false,
      text: "", pending: 0, heardAny: false, queue: Promise.resolve(), unlock,
    };
    recRef.current = r;

    const show = () => {
      const base = typedRef.current ? `${typedRef.current.trimEnd()} ` : "";
      onTextRef.current?.(base + r.text, { cancelled: false });
    };

    r.finishIfDone = () => {
      if (!live() || !r.stopping || r.pending > 0 || (r.seg && !r.seg.done)) return;
      release(r);
      recRef.current = null;
      if (!r.text) setError(r.heardAny ? MESSAGES.no_words : MESSAGES.silence);
      setElapsed(0);
      setStatus("idle");
    };

    // One phrase: its own recording (a complete audio file), sent once its words are wanted.
    const send = (seg) => {
      if (seg.drop || seg.heard < SPEECH_FRAMES || !seg.chunks.length) return;
      r.heardAny = true;
      const blob = new Blob(seg.chunks, { type: seg.rec.mimeType || type || "audio/webm" });
      r.pending += 1;
      r.queue = r.queue.then(async () => {
        if (!live()) return;
        const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
        if (controller) r.controllers.add(controller);
        try {
          const out = await transcribeRef.current(blob, speechLanguage(), controller?.signal, r.text);
          if (!live()) return;                       // cancelled meanwhile: the late words never reach the box
          const words = (out?.text || "").trim();
          if (words) { r.text = r.text ? `${r.text} ${words}` : words; show(); }
        } catch (e) {
          const code = e?.data?.code || e?.code;
          if (live() && code !== "NO_SPEECH") {     // a phrase with no words is skipped; anything else ends it
            setError(serverMessage(e));
            r.stopping = true;
            try { if (r.seg?.rec?.state === "recording") { r.seg.drop = true; r.seg.rec.stop(); } } catch { /* stopped */ }
          }
        } finally {
          if (controller) r.controllers.delete(controller);
          r.pending -= 1;
          r.finishIfDone();
        }
      });
    };

    const newSegment = () => {
      const rec = new window.MediaRecorder(stream, type ? { mimeType: type, audioBitsPerSecond: 48000 } : undefined);
      const now = Date.now();
      const seg = { rec, chunks: [], heard: r.measured ? 0 : SPEECH_FRAMES, began: now, lastVoice: now, done: false, drop: false };
      rec.ondataavailable = (ev) => { if (ev.data && ev.data.size) seg.chunks.push(ev.data); };
      rec.onerror = () => { if (live()) { setError(MESSAGES.generic); abort(); } };
      rec.onstop = () => {
        seg.done = true;
        if (r.discard || !live()) return;
        send(seg);
        r.finishIfDone();
      };
      return seg;
    };

    // End the current phrase and carry straight on recording the next one (cut in a pause, so nothing is lost).
    const cut = (drop = false) => {
      if (r.stopping || !live()) return;
      const old = r.seg;
      let next;
      try {
        next = newSegment();
        next.rec.start(250);
      } catch {
        setError(MESSAGES.generic);
        stop();
        return;
      }
      r.seg = next;
      old.drop = drop;
      try { old.rec.stop(); } catch { /* already stopped */ }
    };

    // the live level: drives the indicator, finds the pauses between phrases and whether anyone spoke at all
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (Ctx) {
        r.audioCtx = new Ctx();
        const analyser = r.audioCtx.createAnalyser();
        analyser.fftSize = 1024;
        r.audioCtx.createMediaStreamSource(stream).connect(analyser);
        const buf = new Float32Array(analyser.fftSize);
        r.measured = true;
        r.timers.push(setInterval(() => {
          analyser.getFloatTimeDomainData(buf);
          let sum = 0;
          for (let i = 0; i < buf.length; i += 1) sum += buf[i] * buf[i];
          const rms = Math.sqrt(sum / buf.length);
          if (!live() || r.stopping) return;
          setLevel(Math.min(1, rms * 8));
          const seg = r.seg;
          if (!seg || seg.rec.state !== "recording") return;
          const now = Date.now();
          if (rms > SPEECH_LEVEL) { seg.heard += 1; seg.lastVoice = now; }
          const quiet = now - seg.lastVoice;
          const length = now - seg.began;
          if (seg.heard >= SPEECH_FRAMES) {
            if (quiet >= PAUSE_MS || (length >= LONG_PHRASE_MS && quiet >= 150) || length >= MAX_PHRASE_MS) cut();
          } else if (length >= IDLE_ROLLOVER_MS) {
            cut(true);                                 // only silence so far: drop it, keep listening
          }
        }, 100));
      }
    } catch {
      r.measured = false;
    }

    try {
      r.seg = newSegment();
      r.seg.rec.onstart = () => { if (live()) setStatus("listening"); };
      r.seg.rec.start(250);
    } catch {
      abort();
      setError(MESSAGES.unsupported);
      return;
    }

    const began = Date.now();
    r.timers.push(setInterval(() => { if (live()) setElapsed(Math.floor((Date.now() - began) / 1000)); }, 250));
    r.limit = setTimeout(() => { if (live()) stop(); }, sessionLimitSeconds * 1000);
  }, [status, sessionLimitSeconds, stop, abort]);

  // Leaving the page, hiding the tab or unmounting ends the dictation; late text is ignored.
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
    .replace(/^\s*\|(\s*:?-{3,}:?\s*\|)+\s*$/gm, "")                       // a table's rule line
    .replace(/^\s*\|(.*)\|\s*$/gm, (_, row) => row.split("|").map((c) => c.trim()).filter(Boolean).join(", "))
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

/** The voice capabilities with both modes switched off once the lease lapsed (or the answer had no usable expiry). */
export function lapsedCaps(caps) {
  if (!caps) return caps;
  return { ...caps, input: { ...(caps.input || {}), enabled: false }, playback: { ...(caps.playback || {}), enabled: false } };
}

/**
 * V-13 / IMP-02: the server's voice capabilities are a signed lease valid for `lease_seconds`. The lease is timed from
 * when the answer arrived (not from the server's clock, so a computer whose clock is wrong still works). Once it runs
 * out without a newer answer (the connection dropped, the server is unreachable), both modes are treated as off, which
 * stops dictation and read aloud, until a fresh answer arrives. An answer without a lease is treated as lapsed.
 */
export function useVoiceLease(caps) {
  const seconds = Number(caps?.lease_seconds);
  const valid = Boolean(caps?.lease) && Number.isFinite(seconds) && seconds > 0;
  const [lapsed, setLapsed] = useState(!valid);
  useEffect(() => {
    if (!valid) { setLapsed(true); return undefined; }
    setLapsed(false);                                     // a fresh lease: timed from now
    const t = setTimeout(() => setLapsed(true), seconds * 1000);
    return () => clearTimeout(t);
  }, [caps?.lease, valid, seconds]);   // eslint-disable-line react-hooks/exhaustive-deps
  return caps && lapsed ? lapsedCaps(caps) : caps;
}
