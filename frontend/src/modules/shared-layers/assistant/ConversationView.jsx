import { useCallback, useEffect, useRef, useState } from "react";
import {
  Loader2, X, ChevronRight, ArrowRight, ArrowDown, ArrowLeft, ShieldCheck, LayoutGrid,
  CalendarDays, BookOpen, CalendarPlus, Clock, LifeBuoy, Wallet, Receipt, Laptop, UserPlus, Globe,
} from "lucide-react";
import zoikoHrIcon from "../../../assets/zoikohr-icon-svg.svg";
import zoikoHrLogo from "../../../assets/zoikohr-logo-svg.svg";
import AssistantAnswer, { UserMessage } from "./MessageBubble";
import Composer from "./Composer";
import ScopeSelector from "./ScopeSelector";
import SystemBanner from "./SystemBanner";
import AssistantMenu from "./AssistantMenu";
import HandoffPanel from "./HandoffPanel";
import MyTicketsPanel from "./MyTicketsPanel";
import HistoryRail from "./HistoryRail";
import VoiceConsentPanel from "./VoiceConsentPanel";
import { speechLanguage, useReadAloud, useVoiceInput, useVoiceLease } from "./useVoice";
import { createPrivacyRequest, recordVoiceAcknowledgment, transcribeSpeech } from "../../../service/assistantService";
import { formatTime12h } from "../../../utils/dateTime";

// First-run content follows the Chatbot Detailed Wireframe v1.0 anatomy
// (intro → 2×2 task cards → welcome → six starter prompts → CTA), with
// employee-facing tasks in place of the public site's sales journeys. Every
// query below routes to an intent the backend actually handles
// (orchestration_service.classify_intent) — don't add one that doesn't.
const TASK_CARDS = [
  { id: "TC-01", title: "My Leave Balance", subtext: "Check your remaining leave days", query: "How many leave days do I have left?", Icon: CalendarDays, tone: "bg-[#E8F1FD] text-[#1D5FD1]" },
  { id: "TC-02", title: "HR Policies", subtext: "Ask about approved company policies", query: "What is the annual leave policy?", Icon: BookOpen, tone: "bg-[#E4F5EC] text-[#15803D]" },
  { id: "TC-03", title: "Request Time Off", subtext: "Book leave in a few guided steps", query: "I want to request annual leave", Icon: CalendarPlus, tone: "bg-[#F1EAFE] text-[#7C3AED]" },
  { id: "TC-04", title: "My Attendance", subtext: "See today's clock-in status", query: "Have I clocked in today?", Icon: Clock, tone: "bg-[#FFEFE3] text-[#C2410C]" },
];

// One entry per HR policy domain the backend classifies
// (assistant/policy_domains.py). Each question routes to policy_qa and is
// answered from the organization's approved knowledge sources.
const POLICY_TOPICS = [
  { id: "leave", label: "Leave & Attendance", query: "What is the sick leave policy?", Icon: CalendarDays },
  { id: "benefits", label: "Benefits & Pay", query: "What benefits am I eligible for?", Icon: Wallet },
  { id: "expenses", label: "Expenses", query: "What receipts do I need for an expense claim?", Icon: Receipt },
  { id: "remote", label: "Remote Work", query: "What is the work from home policy?", Icon: Laptop },
  { id: "lifecycle", label: "Joining & Leaving", query: "What is the notice period if I resign?", Icon: UserPlus },
  { id: "conduct", label: "Code of Conduct", query: "What does the code of conduct say about gifts?", Icon: BookOpen },
  { id: "compliance", label: "Local Rules", query: "Which workplace policies apply to my location?", Icon: Globe },
];

const STARTER_PROMPTS = [
  "What is the annual leave policy?",
  "How many leave days do I have left?",
  "Book 2 days of annual leave",
  "How many sick days do I have?",
  "Have I clocked in today?",
  "Can I speak to HR?",
];

const FOCUS_RING =
  "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--zhr-chat-blue)]";

const HEADER_ICON_BTN =
  `flex h-10 w-10 items-center justify-center rounded-full border border-[var(--zhr-chat-border)] text-[var(--zhr-chat-navy)] hover:bg-[var(--zhr-chat-surface-alt)] ${FOCUS_RING}`;

function prefersReducedMotion() {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Presentational conversation canvas — the docked panel's content. State
 * lives in useAssistantConversation() at the launcher level.
 */
export default function ConversationView({
  turns, conversationId, conversations, scope, setScope, teamMembers, capabilities,
  sending, loadingConversation, streamingTurnId, streamingText, degradedMessage, onSend,
  pendingAttachment, attachmentUploading, attachFile, clearPendingAttachment, refreshCapabilities,
  openConversation, removeConversation, renameCurrentConversation,
  compact = false, headingRef, historyOpen = false, onToggleHistory, onCloseHistory, onNewConversation, onClose,
}) {
  const [input, setInput] = useState("");
  const [supportRequestOpen, setSupportRequestOpen] = useState(false);
  const [myTicketsOpen, setMyTicketsOpen] = useState(false);
  const [showLatest, setShowLatest] = useState(false);
  const [sessionStartedAt] = useState(() => new Date());
  // "Topics" (as on zoikopayroll.com): once a chat has started, the first-run
  // menu is reachable again without starting a new conversation. The thread
  // stays mounted underneath; only the scroll pane's content is swapped.
  const [topicsOpen, setTopicsOpen] = useState(false);
  const conversationScrollRef = useRef(0);
  const scrollRef = useRef(null);
  const panelsRef = useRef(null);
  const stickToBottomRef = useRef(true);

  // ── D10 voice: off unless the organization turned each mode on, a notice before first use (speech input is cloud
  //    transcription with no stored audio; read aloud stays on the device) ──────────────────────────────────────────
  // Dictated words land in the box to check and send (never sent on their own); an answer is read aloud only when the
  // person asks, and only answers the server marks safe to speak (no personal or pay data).
  const [voiceCapsOverride, setVoiceCaps] = useState(null);
  const serverVoiceCaps = voiceCapsOverride || capabilities?.voice || null;
  // V-13: the capabilities are a signed lease; if it lapses without a fresh answer, voice is off until a refresh works
  const voiceCaps = useVoiceLease(serverVoiceCaps);
  const leaseRef = useRef("");
  leaseRef.current = serverVoiceCaps?.lease || "";
  const readAloud = useReadAloud();
  const spokenRef = useRef(false);               // the text in the box came from dictation
  const voice = useVoiceInput({
    transcribe: (blob, language, signal, context) => transcribeSpeech(blob, language, signal, context, leaseRef.current),
    sessionLimitSeconds: voiceCaps?.session_limit_seconds || 120,
    onText: (t, { cancelled } = {}) => { spokenRef.current = !cancelled && Boolean(t.trim()); setInput(t); },
  });
  const inputOn = Boolean(voiceCaps?.input?.enabled) && voice.supported;
  const playbackOn = Boolean(voiceCaps?.playback?.enabled) && readAloud.supported;
  const [noticeMode, setNoticeMode] = useState(null);      // "input" | "playback" while its notice is open
  const [noticeSaving, setNoticeSaving] = useState(false);
  const pendingReadRef = useRef(null);
  useEffect(() => { setVoiceCaps(null); }, [capabilities]);  // a fresh server answer replaces the local copy

  // Turned off (by the organization, the platform or a restriction) while in use: stop at once.
  useEffect(() => { if (!inputOn) voice.abort(); }, [inputOn]);            // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!playbackOn) readAloud.stop(); }, [playbackOn]);   // eslint-disable-line react-hooks/exhaustive-deps
  // Renew the lease while voice can be used: on focus and every refresh_seconds (30 s, half the lease), so a switch-off
  // reaches open panels and a lapsed lease is renewed as soon as the server answers again.
  const refreshMs = (serverVoiceCaps?.refresh_seconds || 30) * 1000;
  useEffect(() => {
    if (!refreshCapabilities || !(serverVoiceCaps?.input?.enabled || serverVoiceCaps?.playback?.enabled)) return undefined;
    const tick = () => { refreshCapabilities(); };
    const timer = setInterval(tick, refreshMs);
    window.addEventListener("focus", tick);
    return () => { clearInterval(timer); window.removeEventListener("focus", tick); };
  }, [refreshCapabilities, refreshMs, serverVoiceCaps?.input?.enabled, serverVoiceCaps?.playback?.enabled]);

  const acknowledge = async (mode, choice) => {
    const caps = await recordVoiceAcknowledgment(mode, voiceCaps?.[mode]?.notice?.version, speechLanguage(), choice);
    setVoiceCaps(caps);
    return caps;
  };
  const toggleMic = () => {
    if (voice.active) { voice.stop(); return; }
    if (!voiceCaps?.input?.acknowledged) { setNoticeMode("input"); return; }
    readAloud.stop();                            // never listen and speak at once
    voice.start(input);
  };
  const requestReadAloud = (id, text) => {
    if (voice.active) voice.stop();
    if (!voiceCaps?.playback?.acknowledged) { pendingReadRef.current = { id, text }; setNoticeMode("playback"); return; }
    readAloud.speak(id, text);
  };
  const acceptNotice = async () => {
    const mode = noticeMode;
    setNoticeSaving(true);
    try {
      await acknowledge(mode, "accepted");
      setNoticeMode(null);
      if (mode === "input") { readAloud.stop(); voice.start(input); }
      if (mode === "playback" && pendingReadRef.current) readAloud.speak(pendingReadRef.current.id, pendingReadRef.current.text);
    } catch (e) {
      window.alert(e.message || "Could not turn on voice. Please try again.");
      refreshCapabilities?.();
    } finally {
      pendingReadRef.current = null;
      setNoticeSaving(false);
    }
  };
  const declineNotice = () => {
    const mode = noticeMode;
    setNoticeMode(null);
    pendingReadRef.current = null;
    acknowledge(mode, "declined").catch(() => {});      // the choice is recorded; typing is unaffected either way
  };
  const voiceInUse = Boolean(voiceCaps?.input?.acknowledged || voiceCaps?.playback?.acknowledged);
  const turnVoiceOff = async () => {
    voice.abort();
    readAloud.stop();
    try {
      for (const mode of ["input", "playback"]) {
        if (voiceCaps?.[mode]?.acknowledged) await acknowledge(mode, "revoked");
      }
    } catch (e) {
      window.alert(e.message || "Could not turn off voice. Please try again.");
    }
  };

  // Scroll contract (wireframe §3.2): follow new content unless the user has
  // deliberately scrolled up, in which case offer a "Latest message" jump.
  const scrollToBottom = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: prefersReducedMotion() ? "auto" : "smooth" });
    stickToBottomRef.current = true;
    setShowLatest(false);
  }, []);

  useEffect(() => {
    if (turns.length === 0 || topicsOpen) return;
    if (stickToBottomRef.current) scrollToBottom();
    else setShowLatest(true);
  }, [turns, streamingText, topicsOpen, scrollToBottom]);

  // A support request or the ticket list was just opened: bring it into view at the bottom of the conversation.
  useEffect(() => {
    if (!supportRequestOpen && !myTicketsOpen) return;
    requestAnimationFrame(() => {
      panelsRef.current?.scrollIntoView({ block: "end", behavior: prefersReducedMotion() ? "auto" : "smooth" });
    });
  }, [supportRequestOpen, myTicketsOpen]);

  const openTopics = () => {
    conversationScrollRef.current = scrollRef.current?.scrollTop ?? 0;
    setTopicsOpen(true);
    setShowLatest(false);
    requestAnimationFrame(() => {
      scrollRef.current?.scrollTo({ top: 0 });
      scrollRef.current?.querySelector("[data-topics-back]")?.focus();
    });
  };

  const backToConversation = () => {
    setTopicsOpen(false);
    requestAnimationFrame(() => {
      scrollRef.current?.scrollTo({ top: conversationScrollRef.current });
      document.getElementById("zhr-topics-toggle")?.focus();
    });
  };

  const onScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
    stickToBottomRef.current = atBottom;
    if (atBottom) setShowLatest(false);
  };

  useEffect(() => {
    setSupportRequestOpen(false);
    setMyTicketsOpen(false);
    setTopicsOpen(false);
  }, [conversationId]);

  const submit = (text) => {
    const value = text ?? input;
    if (!value.trim() || !conversationId || sending) return;
    if (text === undefined) setInput("");
    const inputMode = text === undefined && spokenRef.current ? "voice" : undefined;
    spokenRef.current = false;
    if (voice.active) voice.abort();             // what is in the box is what is sent; late dictation is ignored
    readAloud.stop();
    setTopicsOpen(false);
    stickToBottomRef.current = true;
    onSend(value, inputMode);
  };

  const exportMyData = async () => {
    try {
      const request = await createPrivacyRequest("export");
      const blob = new Blob([JSON.stringify(request.result, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `hr-assistant-data-export-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      window.alert(e.message || "Could not export your data. Please try again shortly.");
    }
  };

  const deleteMyData = async () => {
    if (!window.confirm("This permanently deletes all your HR Assistant conversations. This cannot be undone. Continue?")) return;
    try {
      await createPrivacyRequest("delete");
      window.location.reload();
    } catch (e) {
      window.alert(e.message || "Could not delete your data. Please try again shortly.");
    }
  };

  const generationOff = capabilities && !capabilities.generation_enabled;
  const ready = Boolean(conversationId) && !sending;
  const showFirstRun = !loadingConversation && turns.length === 0 && !degradedMessage && !supportRequestOpen && !myTicketsOpen;
  const hasConversation = turns.length > 0;
  const showMenu = showFirstRun || (topicsOpen && hasConversation);
  const gutter = compact ? "px-4 min-[601px]:px-5" : "px-5";

  return (
    <div
      className="flex h-full min-h-0 flex-col text-[var(--zhr-chat-navy)]"
      onKeyDown={(e) => {
        if (e.key === "Escape" && topicsOpen) {
          e.stopPropagation();
          backToConversation();
        }
      }}
    >
      {/* CH-01 Branded header */}
      <header className={`flex min-h-[64px] shrink-0 items-center justify-between gap-2 border-b border-[var(--zhr-chat-border)] pt-[env(safe-area-inset-top)] ${gutter}`}>
        <h2 id="zhr-assistant-title" ref={headingRef} tabIndex={-1} className="min-w-0 outline-none">
          <span className="sr-only">Zoiko HR Assistant</span>
          <img src={zoikoHrLogo} alt="" className="h-auto w-[120px] min-[400px]:w-[154px]" />
        </h2>
        <div className="flex items-center gap-2">
          <ScopeSelector teamMembers={teamMembers} scope={scope} onChange={setScope} />
          {generationOff && (
            <span className="rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[11px] font-bold text-slate-600">
              Paused
            </span>
          )}
          <AssistantMenu
            onOpenHistory={onToggleHistory}
            onNewConversation={onNewConversation}
            onSupportRequest={() => setSupportRequestOpen(true)}
            onMyTickets={() => setMyTicketsOpen(true)}
            onExportData={exportMyData}
            onDeleteData={deleteMyData}
            onVoiceOff={voiceInUse ? turnVoiceOff : undefined}
          />
          {onClose && (
            <button type="button" onClick={onClose} aria-label="Close Zoiko HR Assistant" className={HEADER_ICON_BTN}>
              <X className="h-5 w-5" />
            </button>
          )}
        </div>
      </header>

      {historyOpen ? (
        <HistoryRail
          conversations={conversations}
          activeId={conversationId}
          onSelect={(id) => { openConversation(id); onCloseHistory(); }}
          onRename={renameCurrentConversation}
          onDelete={removeConversation}
          onBack={onCloseHistory}
        />
      ) : (
      <div className="relative min-h-0 flex-1">
        <div className={`h-full overflow-y-auto overscroll-contain py-5 ${gutter}`} ref={scrollRef} onScroll={onScroll}>
          <SystemBanner capabilities={capabilities} errorMessage={degradedMessage} onRestrictionLifted={refreshCapabilities} />


          {loadingConversation && (
            <div className="flex h-full items-center justify-center text-[var(--zhr-text-muted)]" role="status">
              <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
              <span className="sr-only">Loading conversation…</span>
            </div>
          )}

          {showMenu && (
            <div id="zhr-assistant-topics" className="flex flex-col gap-5">
              {topicsOpen && (
                <div className="flex flex-col gap-3">
                  <button
                    type="button"
                    data-topics-back
                    onClick={backToConversation}
                    className={`inline-flex w-fit items-center gap-1.5 rounded-md text-[13px] font-semibold text-[var(--zhr-chat-blue)] hover:underline ${FOCUS_RING}`}
                  >
                    <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to conversation
                  </button>
                  <div className="flex items-center gap-2.5 rounded-xl bg-[var(--zhr-chat-surface-alt)] px-3.5 py-2.5">
                    <img src={zoikoHrIcon} alt="" className="h-6 w-6 shrink-0" />
                    <p className="text-sm font-semibold">Choose a topic or a popular question.</p>
                  </div>
                </div>
              )}

              {/* CH-02 Intro */}
              {!topicsOpen && (
              <div className="flex items-start gap-3">
                <img src={zoikoHrIcon} alt="" className="h-8 w-8 shrink-0" />
                <div className="min-w-0">
                  <h3 className="text-[22px] font-bold leading-tight tracking-tight min-[601px]:text-2xl">
                    Hi! I’m the Zoiko HR Assistant.
                  </h3>
                  <p className="mt-2 text-[15px] leading-relaxed text-[var(--zhr-text-secondary)]">
                    I can help with leave, benefits, expenses, remote work, joining and leaving, conduct and other company policies — or connect you with your HR team.
                  </p>
                </div>
              </div>
              )}

              {/* CH-03 Task cards */}
              <ul className="grid grid-cols-2 gap-3 max-[360px]:grid-cols-1">
                {TASK_CARDS.map(({ id, title, subtext, query, Icon, tone }) => (
                  <li key={id}>
                    <button
                      type="button"
                      disabled={!ready}
                      onClick={() => submit(query)}
                      className={`group flex h-full min-h-[44px] w-full flex-col gap-3 rounded-2xl border border-[var(--zhr-chat-border)] bg-white p-4 text-left transition-colors hover:border-[var(--zhr-chat-blue)] hover:bg-[var(--zhr-chat-surface-alt)] disabled:cursor-wait disabled:opacity-60 ${FOCUS_RING}`}
                    >
                      <span className="flex w-full items-start justify-between">
                        <span className={`flex h-10 w-10 items-center justify-center rounded-xl ${tone}`}>
                          <Icon className="h-5 w-5" aria-hidden="true" />
                        </span>
                        <ChevronRight className="h-4 w-4 text-[var(--zhr-chat-blue)] transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
                      </span>
                      <span>
                        <span className="block text-[15px] font-semibold leading-snug">{title}</span>
                        <span className="mt-1 block text-[13px] leading-snug text-[var(--zhr-text-secondary)]">{subtext}</span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>

              {/* HR policy domains */}
              <section aria-labelledby="zhr-policy-topics-heading" className="flex flex-col gap-2">
                <h4 id="zhr-policy-topics-heading" className="text-[13px] font-semibold text-[var(--zhr-text-secondary)]">
                  Browse policies by topic
                </h4>
                <ul className="flex flex-wrap gap-2">
                  {POLICY_TOPICS.map(({ id, label, query, Icon }) => (
                    <li key={id}>
                      <button
                        type="button"
                        disabled={!ready}
                        onClick={() => submit(query)}
                        className={`inline-flex min-h-[36px] items-center gap-1.5 rounded-full border border-[var(--zhr-chat-border)] bg-white px-3.5 text-[13px] font-semibold text-[var(--zhr-chat-navy)] transition-colors hover:border-[var(--zhr-chat-blue)] hover:bg-[var(--zhr-chat-surface-alt)] disabled:cursor-wait disabled:opacity-60 ${FOCUS_RING}`}
                      >
                        <Icon className="h-4 w-4 text-[var(--zhr-chat-blue)]" aria-hidden="true" />
                        {label}
                      </button>
                    </li>
                  ))}
                </ul>
              </section>

              {/* CH-04 Welcome + CH-05 starter prompts */}
              <div className="flex flex-col gap-3">
                {!topicsOpen && (
                <div className="flex items-start gap-2.5">
                  <img src={zoikoHrIcon} alt="" className="h-6 w-6 shrink-0" />
                  <div>
                    <div className="rounded-2xl rounded-tl-md bg-[var(--zhr-chat-bubble)] px-4 py-3 text-[15px] leading-relaxed">
                      <span className="sr-only">Zoiko HR Assistant (AI): </span>
                      <span className="block font-semibold">Welcome! I’m the Zoiko HR Assistant.</span>
                      <span className="block text-[var(--zhr-text-secondary)]">Here are some popular questions to get you started:</span>
                    </div>
                    <time dateTime={sessionStartedAt.toISOString()} className="mt-1.5 block pl-1 text-xs text-[var(--zhr-text-muted)]">
                      {formatTime12h(sessionStartedAt)}
                    </time>
                  </div>
                </div>
                )}

                <ul className="flex flex-col gap-2" aria-label="Popular questions">
                  {STARTER_PROMPTS.map((p) => (
                    <li key={p}>
                      <button
                        type="button"
                        disabled={!ready}
                        onClick={() => submit(p)}
                        className={`flex min-h-[44px] w-full items-center justify-between gap-3 rounded-full border border-[var(--zhr-chat-border)] bg-white px-5 py-2 text-left text-[15px] text-[var(--zhr-chat-blue)] transition-colors hover:border-[var(--zhr-chat-blue)] hover:bg-[var(--zhr-chat-surface-alt)] disabled:cursor-wait disabled:opacity-60 ${FOCUS_RING}`}
                      >
                        <span>{p}</span>
                        <ChevronRight className="h-4 w-4 shrink-0" aria-hidden="true" />
                      </button>
                    </li>
                  ))}
                </ul>
              </div>

              {/* CH-06 CTA — the in-product equivalent of "Book a demo" is a
                  route to a real person on the HR team. */}
              <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-2xl bg-gradient-to-r from-[#0A4C93] to-[#0B5FCC] p-4 text-white">
                <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-white/15">
                  <LifeBuoy className="h-6 w-6" aria-hidden="true" />
                </span>
                <div className="min-w-[150px] flex-1">
                  <p className="text-[17px] font-bold leading-tight">Need help from a person?</p>
                  <p className="mt-0.5 text-[13px] text-white/90">Raise a support request with your HR team.</p>
                </div>
                <button
                  type="button"
                  onClick={() => { setTopicsOpen(false); setSupportRequestOpen(true); }}
                  className="inline-flex min-h-[44px] items-center gap-1.5 rounded-full bg-white px-5 text-sm font-semibold text-[var(--zhr-chat-blue)] hover:bg-[#EEF4FC] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white"
                >
                  Contact HR <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </div>
          )}

          <div role="log" aria-live="polite" aria-relevant="additions" aria-label="Conversation" hidden={topicsOpen} className="space-y-4 text-[15px]">
            {turns.map((turn) => (
              <div key={turn.id} className="space-y-3">
                <UserMessage text={turn.user_input_text} />
                <AssistantAnswer
                  // a request spoken about over several messages shows its form once, under the newest of them
                  turn={turn.workflow_id && turns.some((t) => t.id > turn.id && t.workflow_id === turn.workflow_id) ? { ...turn, workflow_id: null } : turn}
                  conversationId={conversationId}
                  isStreaming={streamingTurnId === turn.id}
                  streamingText={streamingTurnId === turn.id ? streamingText : ""}
                  onWorkflowExecuted={() => {}}
                  readAloud={playbackOn ? { ...readAloud, speak: requestReadAloud } : null}
                  onAsk={(question) => submit(question)}
                />
              </div>
            ))}
          </div>

          {/* Support request and My tickets open BELOW the latest message, where the person is looking — at the top
              of a long conversation they were off screen and had to be scrolled up to. */}
          <div ref={panelsRef}>
            {supportRequestOpen && (
              <HandoffPanel
                conversationId={conversationId}
                turnId={null}
                defaultSummary=""
                onClose={() => setSupportRequestOpen(false)}
                checkOnMount
              />
            )}

            {myTicketsOpen && <MyTicketsPanel onClose={() => setMyTicketsOpen(false)} />}
          </div>
        </div>

        {showLatest && (
          <button
            type="button"
            onClick={scrollToBottom}
            className={`absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full border border-[var(--zhr-chat-border)] bg-white px-3.5 py-2 text-[13px] font-semibold text-[var(--zhr-chat-blue)] shadow-md ${FOCUS_RING}`}
          >
            <ArrowDown className="h-4 w-4" aria-hidden="true" /> Latest message
          </button>
        )}
      </div>
      )}

      {/* CH-07 Composer + CH-08 trust footer — always visible. */}
      {!historyOpen && (
        <div className={`shrink-0 border-t border-[var(--zhr-chat-border)] bg-white pt-3 pb-[max(12px,env(safe-area-inset-bottom))] ${gutter}`}>
          {hasConversation && (
            <button
              id="zhr-topics-toggle"
              type="button"
              onClick={topicsOpen ? backToConversation : openTopics}
              aria-expanded={topicsOpen}
              aria-controls="zhr-assistant-topics"
              className={`mb-2 inline-flex min-h-[28px] items-center gap-1.5 rounded-md text-[13px] font-semibold text-[var(--zhr-chat-blue)] hover:underline ${FOCUS_RING}`}
            >
              <LayoutGrid className="h-4 w-4" aria-hidden="true" /> Topics
            </button>
          )}
          {noticeMode && (
            <VoiceConsentPanel mode={noticeMode} notice={voiceCaps?.[noticeMode]?.notice} onAgree={acceptNotice}
                               onDecline={declineNotice} saving={noticeSaving} />
          )}
          <Composer
            value={input}
            onChange={(v) => { if (!v.trim()) spokenRef.current = false; setInput(v); }}
            onSubmit={() => submit()}
            disabled={!conversationId}
            busy={sending}
            placeholder="Ask about leave, policies or your HR records…"
            pendingAttachment={pendingAttachment}
            attachmentUploading={attachmentUploading}
            onAttachFile={attachFile}
            onClearAttachment={clearPendingAttachment}
            voice={inputOn ? {
              status: voice.status, listening: voice.listening, level: voice.level, elapsed: voice.elapsed,
              active: voice.active, onToggle: toggleMic,
              onCancel: voice.cancel, error: voice.error, onDismissError: voice.clearError,
              onInstall: voice.installAndStart, onDeclineDownload: voice.declineDownload,
            } : null}
          />
          <div className="mt-2.5 flex items-start gap-2.5 text-xs leading-relaxed text-[var(--zhr-text-muted)]">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            <p>
              This AI assistant may make mistakes. Answers use approved Zoiko HR sources and your account permissions —
              check important decisions with your HR team.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
