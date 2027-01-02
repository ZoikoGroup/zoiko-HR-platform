import { AlertCircle, AlertTriangle, ArrowUpRight, Clock, MessageSquarePlus, FileText, ShieldAlert, Loader2, UserCircle2, Volume2, Pause, Play, Square } from "lucide-react";
import { Link } from "react-router-dom";
import zoikoHrIcon from "../../../assets/zoikohr-icon-svg.svg";
import SourceChip from "./SourceChip";
import FeedbackControl from "./FeedbackControl";
import WorkflowPanel from "./WorkflowPanel";
import AgentPlanPanel from "./AgentPlanPanel";
import AnswerText from "./AnswerText";
import HandoffPanel from "./HandoffPanel";

// Wireframe CH-04: a small 24px inline identity mark beside bot messages.
function AssistantAvatar() {
  return <img src={zoikoHrIcon} alt="" className="h-6 w-6 flex-shrink-0" />;
}

export function UserMessage({ text }) {
  return (
    <div className="ml-auto max-w-[85%]">
      <span className="sr-only">You said: </span>
      <p className="whitespace-pre-wrap break-words rounded-2xl rounded-tr-md bg-[var(--zhr-chat-blue)] px-4 py-2.5 leading-relaxed text-white">
        {text}
      </p>
    </div>
  );
}

const READ_BTN =
  "inline-flex min-h-[28px] items-center gap-1 rounded-full px-2 text-[12px] font-semibold text-[var(--zhr-text-muted)] hover:bg-[var(--zhr-chat-surface-alt)] hover:text-[var(--zhr-chat-blue)] focus-visible:outline focus-visible:outline-2 focus-visible:outline-[var(--zhr-chat-blue)]";

/** M4: hear an answer — read aloud, pause, resume, stop. Only shown where the browser can speak. */
function ReadAloudControls({ turn, readAloud }) {
  // D10: on request only, and only for answers the server marks safe to speak (no personal or pay data)
  if (!readAloud?.supported || !turn.answer_text || !turn.read_aloud_allowed) return null;
  const active = readAloud.speakingId === turn.id;
  if (!active) {
    return (
      <button type="button" className={READ_BTN} onClick={() => readAloud.speak(turn.id, turn.answer_text)} aria-label="Read this answer aloud">
        <Volume2 className="h-3.5 w-3.5" aria-hidden="true" /> Read aloud
      </button>
    );
  }
  return (
    <span className="inline-flex items-center gap-0.5" role="group" aria-label="Reading aloud">
      {readAloud.paused ? (
        <button type="button" className={READ_BTN} onClick={readAloud.resume} aria-label="Resume reading">
          <Play className="h-3.5 w-3.5" aria-hidden="true" /> Resume
        </button>
      ) : (
        <button type="button" className={READ_BTN} onClick={readAloud.pause} aria-label="Pause reading">
          <Pause className="h-3.5 w-3.5" aria-hidden="true" /> Pause
        </button>
      )}
      <button type="button" className={READ_BTN} onClick={readAloud.stop} aria-label="Stop reading">
        <Square className="h-3 w-3 fill-current" aria-hidden="true" /> Stop
      </button>
    </span>
  );
}

// Buttons the server attached to an answer: "Open in AI Drafts" after the Copilot prepared a draft, or "Open Leave Requests"
// under an answer read from HR records (the page in the asker's own menu). Only in-app paths set by the server are followed
// (never a link from the answer text).
const IN_APP_ROUTE = /^\/[A-Za-z0-9/_-]+(\?[A-Za-z0-9=&_-]*)?$/;
export function RouteActions({ actions }) {
  const links = (actions || []).filter((a) => a?.route && IN_APP_ROUTE.test(a.route));
  if (!links.length) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-2">
      {links.map((a) => (
        <Link key={a.route} to={a.route}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--zhr-border,#d1d5db)] bg-white px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500">
          {a.type === "open_screen"
            ? <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
            : <FileText className="h-3.5 w-3.5" aria-hidden="true" />} {a.label}
        </Link>
      ))}
    </div>
  );
}

// Questions the server attached to an answer ("Send reminders" under "What needs to be done next?"). Pressing one asks
// that fixed question in the chat, which only builds a plan; nothing runs until the plan is confirmed.
export function AskActions({ actions, onAsk }) {
  const asks = (actions || []).filter((a) => a?.type === "ask" && typeof a.question === "string" && a.question.trim() && a.label);
  if (!asks.length || !onAsk) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-2">
      {asks.map((a) => (
        <button key={a.question} type="button" onClick={() => onAsk(a.question)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--zhr-border,#d1d5db)] bg-white px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500">
          <MessageSquarePlus className="h-3.5 w-3.5" aria-hidden="true" /> {a.label}
        </button>
      ))}
    </div>
  );
}

export default function AssistantAnswer({ turn, streamingText, isStreaming, conversationId, onWorkflowExecuted, readAloud, onAsk }) {
  const inProgress = !turn.completed_at && !streamingText && turn.status !== "failed";

  if (inProgress && !isStreaming) {
    return (
      <div className="flex items-start gap-2.5 max-w-[85%]">
        <AssistantAvatar />
        <div role="status" className="px-4 py-3 rounded-2xl rounded-tl-md bg-[var(--zhr-chat-bubble)] text-[var(--zhr-text-secondary)] flex items-center gap-2 text-xs">
          <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" /> Zoiko HR Assistant is responding…
        </div>
      </div>
    );
  }

  const displayText = isStreaming ? streamingText : turn.answer_text;
  const answerType = turn.answer_type;
  const isConflict = !isStreaming && turn.confidence_state === "conflict";
  const isNoAnswer = answerType === "no_answer";
  // M1-10: the organization's daily AI allowance is used up — not an unreliable answer, so its own label
  const isDailyCap = turn.intent === "daily_cap";
  const isRestricted = answerType === "restricted";
  const showHandoff = !isStreaming && (isNoAnswer || isConflict || isRestricted || turn.next_actions?.some((a) => a.type === "talk_to_hr"));
  const handoffReason = isRestricted ? "restricted" : isConflict ? "conflict" : isDailyCap ? "daily_cap" : "no_reliable_answer";

  const bubbleTone = isConflict || isNoAnswer
    ? { bg: "var(--zhr-evidence-partial-bg)", border: "var(--zhr-evidence-partial-border)", text: "var(--zhr-evidence-partial-text)" }
    : isRestricted
    ? { bg: "var(--zhr-evidence-unavailable-bg)", border: "var(--zhr-evidence-unavailable-border)", text: "var(--zhr-evidence-unavailable-text)" }
    : { bg: "var(--zhr-chat-bubble)", border: "var(--zhr-chat-bubble)", text: "var(--zhr-evidence-grounded-text)" };

  return (
    <div className="flex items-start gap-2.5 max-w-[92%]">
      <AssistantAvatar />
      <div className="flex-1 min-w-0">
        {!isStreaming && turn.subject_name && (
          <p className="mb-1 flex items-center gap-1 text-[10px] font-bold uppercase tracking-wide text-[var(--zhr-text-muted)]">
            <UserCircle2 className="h-3 w-3" /> About {turn.subject_name}
          </p>
        )}
        <div
          style={{ background: bubbleTone.bg, borderColor: bubbleTone.border, color: bubbleTone.text }}
          className="px-4 py-3 rounded-2xl rounded-tl-md border leading-relaxed break-words"
        >
          <span className="sr-only">Zoiko HR Assistant (AI) said: </span>
          {isConflict && (
            <p className="mb-1.5 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wide">
              <AlertTriangle className="h-3.5 w-3.5" /> Sources conflict
            </p>
          )}
          {isDailyCap && (
            <p className="mb-1.5 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wide">
              <Clock className="h-3.5 w-3.5" /> Daily AI limit reached
            </p>
          )}
          {isNoAnswer && !isConflict && !isDailyCap && (
            <p className="mb-1.5 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wide">
              <AlertCircle className="h-3.5 w-3.5" /> No reliable answer
            </p>
          )}
          {isRestricted && (
            <p className="mb-1.5 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wide">
              <ShieldAlert className="h-3.5 w-3.5" /> Restricted
            </p>
          )}
          {turn.status === "failed"
            ? (turn.error_message || "The assistant hit an error. Please try again.")
            : <AnswerText text={displayText} />}
        </div>

        {turn.sources?.length > 0 && !isStreaming && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {turn.sources.map((s, i) => <SourceChip key={i} source={s} />)}
          </div>
        )}

        {!isStreaming && <RouteActions actions={turn.next_actions} />}
        {!isStreaming && <AskActions actions={turn.next_actions} onAsk={onAsk} />}

        {turn.workflow_id && !isStreaming && (
          <WorkflowPanel workflowId={turn.workflow_id} onExecuted={onWorkflowExecuted} />
        )}

        {/* M6: a workflow agent plan the Copilot built; nothing runs until it is confirmed in the panel */}
        {!isStreaming && (turn.next_actions || []).filter((a) => a?.type === "agent_plan" && Number.isInteger(a.plan_id)).map((a) => (
          <AgentPlanPanel key={a.plan_id} planId={a.plan_id} />
        ))}

        {showHandoff && (
          <HandoffPanel conversationId={conversationId} turnId={turn.id} defaultSummary={turn.user_input_text} reason={handoffReason} />
        )}

        {turn.status === "completed" && !isStreaming && (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <FeedbackControl turnId={turn.id} />
            <ReadAloudControls turn={turn} readAloud={readAloud} />
          </div>
        )}
      </div>
    </div>
  );
}
