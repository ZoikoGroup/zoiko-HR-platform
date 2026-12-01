import { Mic, X } from "lucide-react";

/**
 * M4: shown the first time someone taps the microphone. Says plainly how voice works before the browser asks for the
 * microphone; their choice is kept as audit evidence (POST /assistant/voice/consent) and can be withdrawn from the menu.
 */
export default function VoiceConsentPanel({ onAgree, onCancel, saving }) {
  return (
    <div role="dialog" aria-labelledby="zhr-voice-consent-title" className="mb-2 rounded-2xl border border-[var(--zhr-chat-border)] bg-[var(--zhr-chat-surface-alt)] p-3.5 text-[13px] leading-relaxed text-[var(--zhr-chat-navy)]">
      <div className="mb-1.5 flex items-center gap-2">
        <Mic className="h-4 w-4 text-[var(--zhr-chat-blue)]" aria-hidden="true" />
        <p id="zhr-voice-consent-title" className="flex-1 font-semibold">Use your voice with the assistant?</p>
        <button type="button" onClick={onCancel} aria-label="Close" className="text-[var(--zhr-text-muted)] hover:text-[var(--zhr-text-secondary)]">
          <X className="h-4 w-4" />
        </button>
      </div>
      <ul className="mb-3 list-disc space-y-1 pl-5 text-[var(--zhr-text-secondary)]">
        <li>Your browser turns your speech into text. The text appears in the message box so you can check it before you send it.</li>
        <li>Your browser&apos;s speech service may process the audio (for example Google in Chrome, Microsoft in Edge). Zoiko HR never receives, records or stores your voice.</li>
        <li>The microphone is on only while the red indicator shows. It stops after you finish speaking or when you tap it again.</li>
        <li>Answers can be read aloud. You can pause or stop them at any time, and keep typing whenever you prefer.</li>
      </ul>
      <p className="mb-3 text-[12px] text-[var(--zhr-text-muted)]">You can turn voice off again from the assistant menu (⋯).</p>
      <div className="flex gap-2">
        <button
          type="button"
          onClick={onAgree}
          disabled={saving}
          className="min-h-[36px] rounded-full bg-[var(--zhr-chat-blue)] px-4 text-[13px] font-semibold text-white hover:bg-[var(--zhr-chat-blue-hover)] disabled:opacity-60"
        >
          {saving ? "Saving…" : "Turn on voice"}
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="min-h-[36px] rounded-full border border-[var(--zhr-chat-border)] bg-white px-4 text-[13px] font-semibold text-[var(--zhr-chat-navy)]"
        >
          Not now
        </button>
      </div>
    </div>
  );
}
