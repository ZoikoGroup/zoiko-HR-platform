import { Mic, Volume2, X } from "lucide-react";

/**
 * D10: the notice for one voice mode, shown before it is first used. The wording and its version come from the server
 * (voice_policy.NOTICES), so the acknowledgment records exactly what the person saw. Declining keeps typing (or reading)
 * fully available; nothing else changes.
 */
export default function VoiceConsentPanel({ mode, notice, onAgree, onDecline, saving }) {
  if (!notice) return null;
  const Icon = mode === "playback" ? Volume2 : Mic;
  return (
    <div role="dialog" aria-labelledby="zhr-voice-notice-title" className="mb-2 rounded-2xl border border-[var(--zhr-chat-border)] bg-[var(--zhr-chat-surface-alt)] p-3.5 text-[13px] leading-relaxed text-[var(--zhr-chat-navy)]">
      <div className="mb-1.5 flex items-center gap-2">
        <Icon className="h-4 w-4 text-[var(--zhr-chat-blue)]" aria-hidden="true" />
        <p id="zhr-voice-notice-title" className="flex-1 font-semibold">{notice.title}</p>
        <button type="button" onClick={onDecline} aria-label="Close" className="text-[var(--zhr-text-muted)] hover:text-[var(--zhr-text-secondary)]">
          <X className="h-4 w-4" />
        </button>
      </div>
      {/* The text scrolls inside a fixed-height box (not a share of the window), so the buttons stay in view in the chat panel */}
      <div tabIndex={0} aria-label="Voice notice" className="mb-3 max-h-40 space-y-2 overflow-y-auto pr-1 text-[var(--zhr-text-secondary)]">
        {notice.paragraphs.map((p) => <p key={p.slice(0, 40)}>{p}</p>)}
        <p className="text-[12px] text-[var(--zhr-text-muted)]">You can turn voice off again from the assistant menu (⋯).</p>
      </div>
      <div className="flex gap-2">
        <button
          type="button"
          onClick={onAgree}
          disabled={saving}
          className="min-h-[36px] rounded-full bg-[var(--zhr-chat-blue)] px-4 text-[13px] font-semibold text-white hover:bg-[var(--zhr-chat-blue-hover)] disabled:opacity-60"
        >
          {saving ? "Saving…" : notice.accept_label}
        </button>
        <button
          type="button"
          onClick={onDecline}
          className="min-h-[36px] rounded-full border border-[var(--zhr-chat-border)] bg-white px-4 text-[13px] font-semibold text-[var(--zhr-chat-navy)]"
        >
          {notice.decline_label}
        </button>
      </div>
    </div>
  );
}
