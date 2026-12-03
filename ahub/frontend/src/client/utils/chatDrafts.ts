const CHAT_DRAFT_STORAGE_PREFIX = "ahub_chat_draft_";
export const CHAT_DRAFT_CHANGED_EVENT = "ahub:chat-draft-change";

function notifyDraftChanged(sessionId: string, draft: string): void {
  window.dispatchEvent(
    new CustomEvent<{ sessionId: string; draft: string }>(CHAT_DRAFT_CHANGED_EVENT, {
      detail: { sessionId, draft },
    })
  );
}

function storageKey(sessionId: string): string {
  return CHAT_DRAFT_STORAGE_PREFIX + sessionId;
}

export function getChatDraft(sessionId: string | undefined): string {
  if (!sessionId || typeof window === "undefined") return "";

  try {
    return window.localStorage.getItem(storageKey(sessionId)) || "";
  } catch {
    return "";
  }
}

export function storeChatDraft(sessionId: string | undefined, draft: string): void {
  if (!sessionId || typeof window === "undefined") return;

  try {
    const nextDraft = draft.trim() ? draft : "";
    const previousDraft = window.localStorage.getItem(storageKey(sessionId)) || "";
    if (previousDraft === nextDraft) return;

    if (nextDraft) {
      window.localStorage.setItem(storageKey(sessionId), nextDraft);
    } else {
      window.localStorage.removeItem(storageKey(sessionId));
    }
    notifyDraftChanged(sessionId, nextDraft);
  } catch {
    // Ignore unavailable or full browser storage; the input remains usable in memory.
  }
}

export function clearChatDraft(sessionId: string | undefined): void {
  storeChatDraft(sessionId, "");
}
