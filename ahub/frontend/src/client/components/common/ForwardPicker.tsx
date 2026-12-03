import { useEffect, useMemo, useRef, useState } from "react";
import { Search, Send, X, Check } from "lucide-react";
import type { Session, AgentDefinition } from "@shared/types";
import { cn } from "~/lib/utils";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import { MODAL_LAYER_CLASS, ModalPortal } from "@/components/ui/ModalPortal";
import { AgentAvatar } from "./AgentAvatar";

interface ForwardPickerProps {
  /** All sessions; the picker filters out the current one itself. */
  sessions: Session[];
  /** Agent definitions, used to resolve each session's real avatar. */
  agents: AgentDefinition[];
  /** The session the messages are being forwarded FROM (excluded from the list). */
  currentSessionId: string;
  /** How many messages will be forwarded (for the confirm button label). */
  count: number;
  /** Called with the chosen target session ids. */
  onConfirm: (targetSessionIds: string[]) => void;
  onClose: () => void;
}

/**
 * Avatar for a session row, resolved from the agents store (same logic as the
 * sidebar chat list): single chat → that agent's avatar; multi-member group →
 * a small grid of member avatars.
 */
import { getDefaultUserAvatar } from "~/constants/userAvatar";
import { UserAvatar } from "@/components/common/UserAvatar";

function SessionAvatar({ session, agents }: { session: Session; agents: AgentDefinition[] }) {
  if (session.avatar) {
    return (
      <UserAvatar
        avatar={session.avatar}
        name={session.name}
        userId={session.id}
        size={36}
        className="rounded-xl flex-shrink-0"
      />
    );
  }

  const memberIds: string[] = (session as any).memberIds || [];
  const isMultiGroup = session.type === "group" && memberIds.length > 1;

  if (isMultiGroup) {
    return (
      <div
        className={cn(
          "w-9 h-9 rounded-xl bg-muted/40 grid gap-px p-px overflow-hidden flex-shrink-0",
          memberIds.length > 4 ? "grid-cols-3" : "grid-cols-2"
        )}
      >
        {memberIds.slice(0, 9).map((id) => {
          const agent = agents.find((a) => a.id === id);
          const avatar = agent?.avatar || (id.startsWith("u_") ? getDefaultUserAvatar(id) : "");
          return (
            <div key={id} className="w-full h-full bg-background rounded-[1px] overflow-hidden flex items-center justify-center">
              <AgentAvatar
                agentId={agent?.id || id}
                agentType={agent?.type || (id.startsWith("u_") ? "user" : "agent")}
                avatar={avatar}
                name={agent?.name}
                url={agent?.metadata?.url}
                size={12}
                imageClassName="w-full h-full object-cover"
                textClassName="text-[8px] text-muted-foreground"
              />
            </div>
          );
        })}
      </div>
    );
  }

  const agentId = session.type === "group" ? memberIds[0] : (session as any).agentId;
  const agent = agents.find((a) => a.id === agentId);
  return (
    <div className="w-9 h-9 rounded-xl overflow-hidden bg-muted/40 border border-border/40 flex items-center justify-center flex-shrink-0">
      <AgentAvatar
        agentId={agent?.id || agentId}
        agentType={agent?.type}
        avatar={agent?.avatar || session.avatar}
        name={agent?.name || session.name}
        url={agent?.metadata?.url}
        size={36}
        imageClassName="w-full h-full object-cover"
        textClassName="text-base"
      />
    </div>
  );
}

/**
 * Modal that lists all chats (single + group) and lets the user pick one or
 * more targets to forward the selected messages to. Forwarding reuses the
 * WeChat-style chat-record card, so the target's agent(s) also see the content.
 */
export function ForwardPicker({
  sessions,
  agents,
  currentSessionId,
  count,
  onConfirm,
  onClose,
}: ForwardPickerProps) {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    inputRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const candidates = useMemo(() => {
    // Collapse sessions that share the same participants into one logical chat
    // (one row per agent / per group), mirroring the sidebar chat list.
    const groups = new Map<string, Session[]>();
    sessions.forEach((s) => {
      if (s.id.startsWith("sess_ml")) return; // internal/system sessions
      const key =
        s.type === "group" ? [...((s as any).memberIds || [])].sort().join(",") : (s as any).agentId;
      const arr = groups.get(key) || [];
      arr.push(s);
      groups.set(key, arr);
    });

    const q = query.trim();
    return Array.from(groups.values())
      .map((group) => group.sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0))[0])
      .filter((s) => s.id !== currentSessionId)
      .filter((s) => !q || fuzzyMatchFields([s.name, s.id], q))
      .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
  }, [sessions, currentSessionId, query]);

  const toggle = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  return (
    <ModalPortal>
      <div
        className={`fixed inset-0 ${MODAL_LAYER_CLASS} flex items-center justify-center bg-black/40 backdrop-blur-sm animate-in fade-in duration-150`}
        onClick={onClose}
      >
      <div
        className="w-[92vw] max-w-lg max-h-[80vh] flex flex-col rounded-2xl bg-popover border border-premium-border shadow-2xl animate-in zoom-in-95 slide-in-from-bottom-2 duration-200"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-4 pt-4 pb-2">
          <div className="flex items-center gap-2">
            <Send className="w-4 h-4 text-primary" />
            <span className="font-semibold text-sm">转发 {count} 条消息到…</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="w-7 h-7 rounded-lg flex items-center justify-center text-premium-text-tertiary hover:text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
          >
            <X size={16} />
          </button>
        </div>

        {/* Search */}
        <div className="px-4 pb-3">
          <div className="flex items-center gap-2 px-3 h-9 rounded-lg bg-premium-bg-main border border-premium-border/60 focus-within:border-premium-primary/70 transition-colors">
            <Search size={15} className="text-premium-text-tertiary flex-shrink-0" />
            <input
              ref={inputRef}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索聊天（AI 或群聊）…"
              className="flex-1 bg-transparent border-none outline-none text-sm text-premium-text-primary placeholder:text-premium-text-tertiary/60"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                className="text-premium-text-tertiary hover:text-premium-text-primary"
              >
                <X size={13} />
              </button>
            )}
          </div>
        </div>

        {/* List */}
        <div className="flex-1 overflow-y-auto px-2 pb-2 nice-scrollbar">
          {candidates.length === 0 ? (
            <div className="py-16 text-center text-sm text-muted-foreground">
              {sessions.length <= 1 ? "还没有其它聊天" : "没有匹配的聊天"}
            </div>
          ) : (
            <div className="space-y-0.5">
              {candidates.map((s) => {
                const isGroup = s.type === "group";
                const checked = selected.has(s.id);
                return (
                  <button
                    key={s.id}
                    type="button"
                    onClick={() => toggle(s.id)}
                    className={cn(
                      "w-full flex items-center gap-3 px-3 py-2 rounded-xl border border-transparent transition-colors",
                      checked ? "bg-primary/5 border-primary/20" : "hover:bg-premium-bg-hover"
                    )}
                  >
                    <span
                      className={cn(
                        "w-5 h-5 rounded-full border-2 flex items-center justify-center flex-shrink-0 transition-all",
                        checked ? "bg-primary border-primary" : "border-border"
                      )}
                    >
                      {checked && <Check size={12} className="text-primary-foreground" strokeWidth={3} />}
                    </span>
                    <SessionAvatar session={s} agents={agents} />
                    <div className="flex-1 min-w-0 text-left">
                      <div className="text-[13.5px] font-medium truncate">{s.name}</div>
                      <div className="text-[11px] text-muted-foreground">
                        {isGroup ? `群聊 · ${(s as any).memberCount ?? (s as any).memberIds?.length ?? 0} 人` : "单聊"}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-4 py-3 border-t border-border/40 flex items-center justify-between">
          <span className="text-xs text-muted-foreground">已选 {selected.size} 个聊天</span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="h-9 px-4 rounded-xl text-sm font-bold text-premium-text-secondary bg-muted border border-border hover:opacity-80 active:scale-95 transition-all"
            >
              取消
            </button>
            <button
              type="button"
              onClick={() => onConfirm(Array.from(selected))}
              disabled={selected.size === 0}
              className={cn(
                "h-9 px-4 rounded-xl text-sm font-bold flex items-center gap-1.5 transition-all",
                selected.size > 0
                  ? "bg-primary text-primary-foreground shadow-md shadow-primary/20 hover:opacity-90 active:scale-95"
                  : "text-muted-foreground bg-muted border border-border cursor-not-allowed opacity-65"
              )}
            >
              <Send size={14} />
              发送
            </button>
          </div>
        </div>
      </div>
      </div>
    </ModalPortal>
  );
}
