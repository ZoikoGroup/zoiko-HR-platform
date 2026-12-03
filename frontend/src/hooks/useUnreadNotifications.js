/**
 * hooks/useUnreadNotifications.js
 * --------------------------------
 * The unread badge count, on the query cache. There is no push channel, so it polls (default 15 s, only while the tab
 * is visible) and refetches when the tab regains focus. Mutations elsewhere (opening or marking a notification) call
 * publishUnreadCount() with the count the server returned, which writes it straight into the cache, so every mounted
 * badge updates immediately without a refetch. After any change the person makes through the API (MUTATION_EVENT from
 * service/api.js) the count is re-checked at once, so a notification created by that action shows up without waiting (A5).
 */
import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { notificationService } from "../service/notificationService";
import { keys } from "../service/queryKeys";

export const UNREAD_EVENT = "zoiko-notifications-unread";
export const MUTATION_EVENT = "zoiko-api-mutation";       // dispatched by service/api.js after a successful change
// BUG-39: 45 s felt late ("Document approved" only showed up on the next tick); 15 s is a cheap count-only request
export const POLL_MS = 15_000;

/** Tell every mounted badge the server's new unread count (it is written into the query cache by the hook below). */
export function publishUnreadCount(count) {
  if (typeof window === "undefined" || typeof count !== "number") return;
  window.dispatchEvent(new window.CustomEvent(UNREAD_EVENT, { detail: { count } }));
}

export function useUnreadNotifications({ enabled = true, pollMs = POLL_MS } = {}) {
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: keys.notifications.unreadCount(),
    queryFn: ({ signal }) => notificationService.getUnreadCount({ signal }),
    enabled,
    refetchInterval: pollMs,
    staleTime: 0,          // a focus/visibility return always re-checks, as before
    retry: false,          // a failed poll keeps the last known count; the next tick retries
  });
  useEffect(() => {
    if (!enabled) return undefined;
    const onPublished = (e) => qc.setQueryData(keys.notifications.unreadCount(), { unread_count: Number(e.detail?.count) || 0 });
    // the query client re-checks on tab visibility; a plain window focus (no tab switch) should too, as it always did
    const onFocus = () => qc.invalidateQueries({ queryKey: keys.notifications.unreadCount() });
    window.addEventListener(UNREAD_EVENT, onPublished);
    window.addEventListener("focus", onFocus);
    window.addEventListener(MUTATION_EVENT, onFocus);
    return () => {
      window.removeEventListener(UNREAD_EVENT, onPublished);
      window.removeEventListener("focus", onFocus);
      window.removeEventListener(MUTATION_EVENT, onFocus);
    };
  }, [enabled, qc]);
  // The query that is mounted reads the shared cache, so the count it shows is the one last written by any source.
  const count = enabled ? Number(query.data?.unread_count) || 0 : 0;
  return { count, ready: enabled && query.data !== undefined, refresh: () => query.refetch() };
}
