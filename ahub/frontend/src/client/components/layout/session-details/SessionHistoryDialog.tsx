import React from "react";
import { History, Search, X, FolderOpen, Trash2, Loader2 } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import type { Session } from "@shared/types";

export interface ProjectGroup {
  id: string;
  label: string;
  path?: string;
  sessions: Session[];
}

export interface ProjectFilter {
  id: string;
  label: string;
  count: number;
  path?: string;
}

export interface SessionHistoryDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  historicalSessions: Session[];
  filteredHistoricalSessions: Session[];
  filteredHistoryProjectGroups: ProjectGroup[];
  historyQuery: string;
  setHistoryQuery: (query: string) => void;
  historyProjectFilters: ProjectFilter[];
  historyProjectFilter: string;
  setHistoryProjectFilter: (filterId: string) => void;
  historyDeleteId: string | null;
  setHistoryDeleteId: (id: string | null) => void;
  historyDeletingId: string | null;
  historyTitleFor: (session: Session) => string;
  historyDateFor: (timestamp: number) => string;
  normalizeHistoryTitle: (content: string) => string;
  handleHistoryDelete: (session: Session) => Promise<void>;
  onSelectSession: (sessionId: string) => void;
}

export function SessionHistoryDialog({
  open,
  onOpenChange,
  historicalSessions,
  filteredHistoricalSessions,
  filteredHistoryProjectGroups,
  historyQuery,
  setHistoryQuery,
  historyProjectFilters,
  historyProjectFilter,
  setHistoryProjectFilter,
  historyDeleteId,
  setHistoryDeleteId,
  historyDeletingId,
  historyTitleFor,
  historyDateFor,
  normalizeHistoryTitle,
  handleHistoryDelete,
  onSelectSession,
}: SessionHistoryDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        hideClose
        className="w-[92vw] max-w-md gap-0 overflow-hidden rounded-2xl border-premium-border/70 bg-background p-0 shadow-2xl sm:max-w-lg"
      >
        <DialogHeader className="border-b border-premium-border/60 px-5 py-4 pr-12 text-left">
          <DialogTitle className="flex items-center gap-2 text-[16px] font-semibold text-premium-text-primary">
            <History size={17} className="text-premium-text-secondary" />
            聊天记录
          </DialogTitle>
          <DialogDescription className="text-[12px] text-premium-text-tertiary">
            共 {historicalSessions.length} 条历史会话
          </DialogDescription>
        </DialogHeader>

        <button
          type="button"
          aria-label="关闭聊天记录"
          onClick={() => onOpenChange(false)}
          className="absolute right-4 top-4 flex h-8 w-8 items-center justify-center rounded-md text-premium-text-tertiary transition-colors hover:bg-premium-bg-hover hover:text-premium-text-primary"
        >
          <X size={17} />
        </button>

        <div className="border-b border-premium-border/60 bg-premium-bg-main px-4 py-3">
          <div className="h-9 bg-premium-bg-secondary/45 rounded-md px-3 text-sm text-premium-text-tertiary flex items-center gap-2 border border-premium-border/60 focus-within:border-primary/35 focus-within:ring-2 focus-within:ring-primary/10 transition-[border-color,box-shadow]">
            <Search className="text-premium-text-tertiary flex-shrink-0" size={14} />
            <input
              type="text"
              placeholder="搜索聊天记录"
              value={historyQuery}
              onChange={(event) => setHistoryQuery(event.target.value)}
              autoFocus
              className="bg-transparent border-none outline-none w-full text-sm text-premium-text-primary placeholder:text-premium-text-tertiary"
            />
            {historyQuery && (
              <button
                type="button"
                aria-label="清空搜索"
                onClick={() => setHistoryQuery("")}
                className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-premium-text-tertiary hover:bg-premium-bg-hover hover:text-premium-text-primary transition-colors"
              >
                <X size={14} />
              </button>
            )}
          </div>
          <div className="nice-scrollbar mt-3 -mx-1 flex gap-1.5 overflow-x-auto px-1 pb-0.5" aria-label="按项目筛选聊天记录">
            {historyProjectFilters.map((filter) => {
              const active = historyProjectFilter === filter.id;
              return (
                <button
                  key={filter.id}
                  type="button"
                  aria-pressed={active}
                  title={filter.path || filter.label}
                  onClick={() => {
                    setHistoryProjectFilter(filter.id);
                    setHistoryDeleteId(null);
                  }}
                  className={`flex h-8 shrink-0 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium transition-colors ${
                    active
                      ? "border-primary/30 bg-primary/10 text-primary"
                      : "border-premium-border/70 bg-transparent text-premium-text-tertiary hover:bg-premium-bg-hover hover:text-premium-text-primary"
                  }`}
                >
                  {filter.id !== "all" && <FolderOpen size={13} />}
                  <span className="max-w-32 truncate">{filter.label}</span>
                  <span className="tabular-nums opacity-65">{filter.count}</span>
                </button>
              );
            })}
          </div>
        </div>

        <div className="max-h-[58vh] overflow-y-auto p-2 nice-scrollbar">
          {historicalSessions.length === 0 ? (
            <div className="px-4 py-12 text-center">
              <History size={24} className="mx-auto text-premium-text-tertiary/70 mb-2" />
              <p className="text-[13px] text-premium-text-tertiary">暂无聊天记录</p>
            </div>
          ) : filteredHistoricalSessions.length === 0 ? (
            <div className="px-4 py-12 text-center">
              <Search size={24} className="mx-auto text-premium-text-tertiary/70 mb-2" />
              <p className="text-[13px] text-premium-text-tertiary">没有匹配的聊天记录</p>
            </div>
          ) : (
            <div className="space-y-4">
              {filteredHistoryProjectGroups.map((project) => (
                <section key={project.id} aria-label={`${project.label} 项目会话`}>
                  <div className="mb-1.5 flex items-center gap-2 px-2">
                    <FolderOpen size={14} className="shrink-0 text-primary/80" />
                    <span className="min-w-0 truncate text-xs font-semibold text-premium-text-primary">
                      {project.label}
                    </span>
                    <span className="shrink-0 text-xs tabular-nums text-premium-text-tertiary">
                      {project.sessions.length}
                    </span>
                    {project.path && (
                      <span className="min-w-0 truncate text-[11px] text-premium-text-tertiary/80">
                        {project.path}
                      </span>
                    )}
                  </div>
                  <div className="space-y-0.5">
                    {project.sessions.map((s) => {
                      const isDeleting = historyDeletingId === s.id;
                      const isConfirming = historyDeleteId === s.id;
                      return (
                        <div
                          key={s.id}
                          className="group flex items-center gap-1 rounded-lg transition-colors hover:bg-premium-bg-hover"
                        >
                          <button
                            type="button"
                            disabled={isDeleting}
                            onClick={() => onSelectSession(s.id)}
                            className="min-w-0 flex-1 rounded-lg px-3 py-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-primary/20 disabled:cursor-wait disabled:opacity-60"
                          >
                            <div className="flex items-start justify-between gap-3">
                              <div className="min-w-0 flex-1">
                                <div className="truncate text-[14px] font-medium text-premium-text-primary">
                                  {historyTitleFor(s)}
                                </div>
                                {s.lastMessage?.content && (
                                  <div className="mt-1 truncate text-[12px] text-premium-text-tertiary">
                                    {normalizeHistoryTitle(s.lastMessage.content).slice(0, 72)}
                                  </div>
                                )}
                              </div>
                              <span className="shrink-0 text-[11px] text-premium-text-tertiary">
                                {historyDateFor(s.updatedAt)}
                              </span>
                            </div>
                          </button>
                          {isConfirming ? (
                            <div className="mr-2 flex shrink-0 items-center gap-1.5">
                              <button
                                type="button"
                                disabled={isDeleting}
                                onClick={() => setHistoryDeleteId(null)}
                                className="rounded-md px-2 py-1 text-[11px] text-premium-text-tertiary hover:bg-premium-bg-main hover:text-premium-text-primary disabled:opacity-50"
                              >
                                取消
                              </button>
                              <button
                                type="button"
                                disabled={isDeleting}
                                onClick={() => void handleHistoryDelete(s)}
                                className="flex items-center gap-1 rounded-md bg-destructive px-2 py-1 text-[11px] text-white hover:opacity-90 disabled:opacity-60"
                              >
                                {isDeleting && <Loader2 size={12} className="animate-spin" />}
                                {isDeleting ? "删除中" : "确认删除"}
                              </button>
                            </div>
                          ) : (
                            <button
                              type="button"
                              aria-label={`删除会话：${historyTitleFor(s)}`}
                              title="删除会话"
                              disabled={isDeleting}
                              onClick={() => setHistoryDeleteId(s.id)}
                              className="mr-2 flex size-8 shrink-0 items-center justify-center rounded-md text-premium-text-tertiary opacity-100 transition-colors hover:bg-destructive/10 hover:text-destructive sm:opacity-0 sm:group-hover:opacity-100 sm:group-focus-within:opacity-100 focus-visible:opacity-100 disabled:opacity-50"
                            >
                              <Trash2 size={15} />
                            </button>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </section>
              ))}
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

