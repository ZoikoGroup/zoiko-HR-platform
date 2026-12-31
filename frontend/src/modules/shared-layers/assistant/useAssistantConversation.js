import { useCallback, useEffect, useRef, useState } from "react";
import {
  createConversation, listConversations, deleteConversation, renameConversation,
  listTurns, createTurn, streamTurn, getCapabilities, getTeamScope, uploadAttachment,
} from "../../../service/assistantService";

const INTERRUPTED = { status: "failed", error_message: "This answer was interrupted. Please ask again." };

/**
 * Shared engine behind every assistant surface (WF-01 docked panel, WF-02
 * full workspace, WF-03 mobile) so they present the same conversation state
 * through different layouts rather than three divergent implementations.
 */
export function useAssistantConversation(active = true) {
  const [conversationId, setConversationId] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [turns, setTurns] = useState([]);
  const [scope, setScope] = useState(null); // null = self; otherwise {id, full_name}
  const [teamMembers, setTeamMembers] = useState([]);
  const [capabilities, setCapabilities] = useState(null);
  const [sending, setSending] = useState(false);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [streamingTurnId, setStreamingTurnId] = useState(null);
  const [streamingText, setStreamingText] = useState("");
  const [degradedMessage, setDegradedMessage] = useState(null);
  const [pendingAttachment, setPendingAttachment] = useState(null);
  const [attachmentUploading, setAttachmentUploading] = useState(false);
  const stopStreamRef = useRef(null);

  const refreshConversations = useCallback(async () => {
    try {
      const res = await listConversations();
      setConversations(res.items || []);
      return res.items || [];
    } catch {
      return [];
    }
  }, []);

  // The answer as it is written, then the finished turn.
  const followStream = useCallback((turnId) => {
    setStreamingTurnId(turnId);
    setStreamingText("");
    const stop = streamTurn(turnId, (eventName, data) => {
      // Real per-token deltas from the backend are incremental chunks,
      // not the whole text so far — must accumulate, not replace, or
      // the UI only ever shows the single latest chunk.
      if (eventName === "text.delta") setStreamingText((prev) => prev + data.delta);
      if (eventName === "turn.completed" || eventName === "error") {
        setStreamingTurnId(null);
        setTurns((prev) => prev.map((t) => (t.id === turnId ? { ...t, ...(data.id ? data : {}) } : t)));
        stop();
      }
    });
    stopStreamRef.current = stop;
  }, []);

  const openConversation = useCallback(async (id) => {
    setLoadingConversation(true);
    setDegradedMessage(null);
    try {
      const res = await listTurns(id);
      setConversationId(id);
      // The page was closed while an answer was being written: the newest one continues, an older one says so instead of
      // "responding…" for ever.
      const items = res.items || [];
      const unfinished = (t) => !t.completed_at && t.status !== "failed";
      const last = items[items.length - 1];
      const resume = last && unfinished(last) && last.status === "generating" ? last.id : null;
      setTurns(items.map((t) => (unfinished(t) && t.id !== resume ? { ...t, ...INTERRUPTED } : t)));
      if (resume) followStream(resume);
    } catch (e) {
      setDegradedMessage(e.message || "Could not open that conversation.");
    } finally {
      setLoadingConversation(false);
    }
  }, [followStream]);

  const startNewConversation = useCallback(async () => {
    setLoadingConversation(true);
    setDegradedMessage(null);
    try {
      const conv = await createConversation();
      setConversationId(conv.id);
      setTurns([]);
      await refreshConversations();
      return conv.id;
    } catch (e) {
      setDegradedMessage(e.message || "Could not start a conversation.");
      return null;
    } finally {
      setLoadingConversation(false);
    }
  }, [refreshConversations]);

  const removeConversation = useCallback(async (id) => {
    await deleteConversation(id);
    await refreshConversations();
    if (id === conversationId) {
      setConversationId(null);
      setTurns([]);
    }
  }, [conversationId, refreshConversations]);

  const renameCurrentConversation = useCallback(async (id, title) => {
    await renameConversation(id, title);
    await refreshConversations();
  }, [refreshConversations]);

  const refreshCapabilities = useCallback(async () => {
    try {
      setCapabilities(await getCapabilities());
    } catch {
      // Advisory only.
    }
  }, []);

  const initializedRef = useRef(false);
  useEffect(() => {
    if (!active || initializedRef.current) return;
    initializedRef.current = true;
    (async () => {
      const items = await refreshConversations();
      if (items.length > 0) {
        await openConversation(items[0].id);
      } else {
        await startNewConversation();
      }
      await refreshCapabilities();
      try {
        const res = await getTeamScope();
        setTeamMembers(res.members || []);
      } catch {
        // No team = individual contributor; ScopeSelector just won't render.
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  const attachFile = useCallback(async (file) => {
    if (!conversationId || !file) return;
    setAttachmentUploading(true);
    setDegradedMessage(null);
    try {
      const attachment = await uploadAttachment(conversationId, file);
      setPendingAttachment(attachment);
    } catch (e) {
      setDegradedMessage(e.message || "Could not upload that file.");
    } finally {
      setAttachmentUploading(false);
    }
  }, [conversationId]);

  const clearPendingAttachment = useCallback(() => setPendingAttachment(null), []);

  // inputMode "voice": the person spoke the question (M4) — recorded with the turn, the text is all that is sent
  const send = useCallback(async (text, inputMode) => {
    const messageText = (text || "").trim();
    if (!messageText || !conversationId || sending) return;
    setSending(true);
    setDegradedMessage(null);
    const attachmentId = pendingAttachment?.id;
    const attachmentName = pendingAttachment?.file_name;
    setPendingAttachment(null);

    const placeholder = {
      id: `pending-${Date.now()}`,
      user_input_text: attachmentName ? `${messageText}  📎 ${attachmentName}` : messageText,
      status: "accepted", answer_text: null, sources: [], next_actions: [], completed_at: null,
    };
    setTurns((prev) => [...prev, placeholder]);

    try {
      const turn = await createTurn(conversationId, messageText, scope?.id, attachmentId,
        typeof window !== "undefined" ? window.location.pathname : undefined, inputMode);
      setTurns((prev) => prev.map((t) => (t === placeholder ? { ...turn, input_mode: inputMode } : t)));
      refreshConversations();

      if (turn.answer_text || turn.status === "generating") {
        followStream(turn.id);
      }
    } catch (e) {
      // A server fault (5xx, or no response) is never shown as-is: its text may carry internal details.
      const shown = e?.status && e.status < 500 ? e.message : "The assistant is temporarily unavailable. Please try again shortly.";
      setTurns((prev) => prev.map((t) => (t === placeholder ? { ...t, status: "failed", error_message: shown } : t)));
    } finally {
      setSending(false);
    }
  }, [conversationId, sending, scope, pendingAttachment, refreshConversations, followStream]);

  useEffect(() => () => { stopStreamRef.current?.(); }, []);

  return {
    conversationId, conversations, turns, scope, setScope, teamMembers, capabilities,
    sending, loadingConversation, streamingTurnId, streamingText, degradedMessage,
    pendingAttachment, attachmentUploading, attachFile, clearPendingAttachment,
    send, openConversation, startNewConversation, removeConversation, renameCurrentConversation,
    refreshCapabilities,
  };
}
