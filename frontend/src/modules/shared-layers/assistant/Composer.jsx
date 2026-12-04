import { useLayoutEffect, useRef } from "react";
import { Send, Paperclip, X, Loader2, FileText, Mic, Square } from "lucide-react";

const ACCEPTED = ".pdf,.txt,.doc,.docx,.png,.jpg,.jpeg";
const MAX_LINES_HEIGHT = 120; // 5 lines × 24px (wireframe CH-07: 1–5 line auto-expanding)

const FOCUS_RING =
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--zhr-chat-blue)]";

/**
 * CH-07 persistent composer. `disabled` blocks typing entirely (no
 * conversation yet); `busy` only blocks sending, so the next question can be
 * drafted while an answer is still streaming.
 */
export default function Composer({
  value, onChange, onSubmit, disabled, busy = false, placeholder,
  pendingAttachment, attachmentUploading, onAttachFile, onClearAttachment,
  // D10: { status, listening, active, onToggle, onCancel, error, onDismissError, onInstall, onDeclineDownload } —
  // absent when speech input is not enabled here or this browser cannot recognise speech on the device
  voice = null,
}) {
  const fileInputRef = useRef(null);
  const textareaRef = useRef(null);
  const canSend = !disabled && !busy && value.trim().length > 0;

  useLayoutEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, MAX_LINES_HEIGHT)}px`;
  }, [value]);

  const send = () => {
    if (canSend) onSubmit();
  };

  return (
    <div className="shrink-0">
      {(pendingAttachment || attachmentUploading) && (
        <div className="mb-1.5 flex items-center gap-1.5 rounded-full border border-[var(--zhr-chat-border)] bg-[var(--zhr-chat-surface-alt)] px-3 py-1 text-[11px] font-semibold text-[var(--zhr-text-secondary)] w-fit max-w-full">
          {attachmentUploading ? (
            <><Loader2 className="h-3 w-3 shrink-0 animate-spin" /> Uploading...</>
          ) : (
            <>
              <FileText className="h-3 w-3 shrink-0" />
              <span className="truncate">{pendingAttachment.file_name}</span>
              <button type="button" onClick={onClearAttachment} aria-label="Remove attachment" className="shrink-0 text-[var(--zhr-text-muted)] hover:text-[var(--zhr-text-secondary)]">
                <X className="h-3 w-3" />
              </button>
            </>
          )}
        </div>
      )}
      {voice?.active && (
        <div role="status" className="mb-1.5 flex w-fit max-w-full items-center gap-2 rounded-full bg-red-50 px-3 py-1 text-[12px] font-semibold text-red-700">
          {voice.listening ? (
            <span className="relative flex h-2.5 w-2.5" aria-hidden="true">
              <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-red-400 opacity-75" />
              <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-red-600" />
            </span>
          ) : (
            <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
          )}
          <span>
            {{
              checking: "Checking on-device speech…",
              downloading: "Installing the on-device speech pack…",
              starting: "Starting the microphone…",
              listening: "Microphone on (on-device). Speak, then check the text and press Send",
              stopping: "Finishing…",
            }[voice.status] || "Microphone"}
          </span>
          <button type="button" onClick={voice.onCancel} className="ml-1 underline underline-offset-2 hover:text-red-900">
            Cancel
          </button>
        </div>
      )}
      {voice?.status === "needs-download" && (
        <div role="alert" className="mb-1.5 rounded-xl bg-[var(--zhr-chat-surface-alt)] px-3 py-2 text-[12px] text-[var(--zhr-text-secondary)]">
          <p className="mb-1.5">On-device speech recognition needs a one-time language pack from your browser. Audio still never leaves your device.</p>
          <div className="flex gap-2">
            <button type="button" onClick={voice.onInstall} className="rounded-full bg-[var(--zhr-chat-blue)] px-3 py-1 font-semibold text-white">Install</button>
            <button type="button" onClick={voice.onDeclineDownload} className="rounded-full border border-[var(--zhr-chat-border)] bg-white px-3 py-1 font-semibold text-[var(--zhr-chat-navy)]">Keep typing</button>
          </div>
        </div>
      )}
      {voice?.error && !voice.active && (
        <p role="alert" className="mb-1.5 flex w-fit max-w-full items-start gap-2 rounded-xl bg-amber-50 px-3 py-1.5 text-[12px] text-amber-800">
          <span className="flex-1">{voice.error}</span>
          <button type="button" onClick={voice.onDismissError} aria-label="Dismiss" className="shrink-0"><X className="h-3.5 w-3.5" /></button>
        </p>
      )}
      <form onSubmit={(e) => { e.preventDefault(); send(); }}>
        <input
          ref={fileInputRef}
          type="file"
          accept={ACCEPTED}
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) onAttachFile?.(file);
            e.target.value = "";
          }}
        />
        <div className="flex items-end gap-1 rounded-[28px] border border-[var(--zhr-chat-border)] bg-white p-1.5 focus-within:border-[var(--zhr-chat-blue)] focus-within:ring-2 focus-within:ring-[var(--zhr-chat-blue)]/15">
          {onAttachFile ? (
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={disabled || attachmentUploading}
              aria-label="Attach a file"
              className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-[var(--zhr-text-muted)] hover:text-[var(--zhr-chat-blue)] disabled:opacity-50 ${FOCUS_RING}`}
            >
              <Paperclip className="h-5 w-5" />
            </button>
          ) : (
            <span className="w-3.5 shrink-0" />
          )}
          <label htmlFor="zhr-assistant-input" className="sr-only">{placeholder || "Ask about HR"}</label>
          <textarea
            id="zhr-assistant-input"
            ref={textareaRef}
            rows={1}
            placeholder={placeholder || "Ask about HR..."}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={(e) => {
              // Enter sends, Shift+Enter breaks a line; never send mid-IME composition.
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                e.preventDefault();
                send();
              }
            }}
            disabled={disabled}
            className="max-h-[120px] min-h-[24px] flex-1 resize-none self-center bg-transparent py-2 text-[15px] leading-6 text-[var(--zhr-chat-navy)] outline-none placeholder:text-[var(--zhr-text-muted)] disabled:opacity-60"
          />
          {voice && (
            <button
              type="button"
              onClick={voice.onToggle}
              disabled={disabled}
              aria-pressed={voice.active}
              aria-label={voice.active ? "Stop dictation" : "Dictate your question"}
              title={voice.active ? "Stop dictation" : "Dictate your question"}
              className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full transition-colors disabled:opacity-50 ${FOCUS_RING} ${
                voice.active ? "bg-red-600 text-white hover:bg-red-700" : "text-[var(--zhr-text-muted)] hover:text-[var(--zhr-chat-blue)]"
              }`}
            >
              {voice.active ? <Square className="h-4 w-4 fill-current" /> : <Mic className="h-5 w-5" />}
            </button>
          )}
          <button
            type="submit"
            disabled={!canSend}
            aria-label={busy ? "Sending…" : "Send message"}
            className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-[var(--zhr-chat-blue)] text-white transition-colors hover:bg-[var(--zhr-chat-blue-hover)] disabled:cursor-not-allowed disabled:opacity-40 ${FOCUS_RING}`}
          >
            {busy ? <Loader2 className="h-5 w-5 animate-spin" /> : <Send className="h-5 w-5" />}
          </button>
        </div>
      </form>
    </div>
  );
}
