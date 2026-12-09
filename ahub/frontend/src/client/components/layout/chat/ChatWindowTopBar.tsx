import React from "react";
import { ChevronDown, Cloud, FolderOpen, LoaderCircle, MoreVertical, Plus, X } from "lucide-react";
import type { AgentDefinition, Session } from "@shared/types";
import { useEdenStore } from "~/store/useEdenStore";
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { UnreadCountBadge } from "@/components/ui/UnreadCountBadge";
import { MobileBackButton } from "@/components/common/MobileBackButton";
import { LifestyleAgentSwitcher } from "../../chat/LifestyleAgentSwitcher";
import { ContextUsagePill } from "../../chat/ContextUsagePill";
import {
  SESSION_TAB_TITLE_MAX_LENGTH,
  sessionTabTitle,
} from "./ChatWindowParts";

const SessionTabsDropdownContent = DropdownMenuContent as React.ComponentType<
  React.PropsWithChildren<{
    align?: "start" | "center" | "end";
    sideOffset?: number;
    avoidCollisions?: boolean;
    className?: string;
    style?: React.CSSProperties;
  }>
>;

export interface ProjectFilterItem {
  id: string;
  label: string;
  path?: string;
  count: number;
}

export interface ProjectSessionGroup {
  id: string;
  label: string;
  sessions: Session[];
}

export interface ChatWindowTopBarProps {
  session: Session;
  sessionId: string;
  agents: AgentDefinition[];
  sessions: Session[];
  isCloudSession: boolean;
  isDirectFriendSession?: boolean;
  isFavoritesSession: boolean;
  isLifestyleCurrentSession: boolean;
  showDirectSessionTabs: boolean;
  visibleSessionTabs: Session[];
  overflowSessionTabs: Session[];
  editingSessionTabId: string | null;
  editingSessionTabTitle: string;
  setEditingSessionTabId: (id: string | null) => void;
  setEditingSessionTabTitle: (title: string) => void;
  saveSessionTabTitle: (targetSessionId: string, rawTitle: string) => void;
  startSessionTabTitleEdit: (targetSession: Session) => void;
  handleSwitchSession: (targetSessionId: string) => void;
  closeSessionTab: (targetSessionId: string) => void;
  handleCreateNewSession: () => void;
  openHeaderDetailsDrawer: () => void;
  setActiveSessionId: (id: string | null) => void;
  unreadCounts: Record<string, number>;
  allSessionMessages?: Map<string, any[]>;
  sessionTabsHeaderRef: React.RefObject<HTMLDivElement | null>;
  sessionTabViewportRef: React.RefObject<HTMLDivElement | null>;
  overflowTabsTriggerRef: React.RefObject<HTMLButtonElement | null>;
  updateOverflowMenuGeometry: () => void;
  overflowMenuGeometry: { width: number; rightOffset: number };
  overflowProjectFilters: ProjectFilterItem[];
  overflowProjectFilterId: string;
  setOverflowProjectFilterId: (id: string) => void;
  overflowSessionProjectGroups: ProjectSessionGroup[];
}

export function ChatWindowTopBar({
  session,
  sessionId,
  agents,
  sessions,
  isCloudSession,
  isDirectFriendSession = false,
  isFavoritesSession,
  isLifestyleCurrentSession,
  showDirectSessionTabs,
  visibleSessionTabs,
  overflowSessionTabs,
  editingSessionTabId,
  editingSessionTabTitle,
  setEditingSessionTabId,
  setEditingSessionTabTitle,
  saveSessionTabTitle,
  startSessionTabTitleEdit,
  handleSwitchSession,
  closeSessionTab,
  handleCreateNewSession,
  openHeaderDetailsDrawer,
  setActiveSessionId,
  unreadCounts,
  allSessionMessages,
  sessionTabsHeaderRef,
  sessionTabViewportRef,
  overflowTabsTriggerRef,
  updateOverflowMenuGeometry,
  overflowMenuGeometry,
  overflowProjectFilters,
  overflowProjectFilterId,
  setOverflowProjectFilterId,
  overflowSessionProjectGroups,
}: ChatWindowTopBarProps) {
  const sessionRunningStates = useEdenStore((state) => state.sessionRunningStates);
  return (
    <div
      ref={sessionTabsHeaderRef}
      className="h-14 px-2 sm:px-5 flex items-center gap-2 border-b border-premium-border/60 bg-premium-bg-main z-20 sticky top-0 md:relative overflow-hidden select-none [-webkit-app-region:drag]"
      style={{ WebkitAppRegion: "drag" } as React.CSSProperties}
    >
      <div className="flex items-center flex-1 min-w-0 gap-2">
        {/* Back Button for Mobile */}
        <MobileBackButton
          onClick={() => setActiveSessionId(null)}
          className="md:hidden h-10 w-10 text-premium-text-primary hover:text-premium-text-primary active:text-premium-text-primary [-webkit-app-region:no-drag]"
          style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
          iconClassName="h-6 w-6"
        />

        <div
          className={`min-w-0 ${showDirectSessionTabs ? "shrink-0 max-w-28 sm:max-w-[30%]" : "flex-1 px-2 md:px-0"}`}
        >
          <div className="flex items-center gap-1.5 min-w-0">
            {isLifestyleCurrentSession ? (
              <LifestyleAgentSwitcher
                session={session}
                agents={agents}
                sessions={sessions}
                activeSessionId={sessionId}
                isCloudSession={isCloudSession}
              />
            ) : (
              <h2 className="min-w-0 font-medium text-[15px] sm:text-base truncate md:text-left text-center text-premium-text-primary flex items-center gap-1.5 pointer-events-none select-none">
                <span className="truncate">{session.name}</span>
                {isCloudSession && (
                  <span
                    title="当前处于云端模式（弹性云端沙盒）"
                    className="inline-flex items-center shrink-0 select-none cursor-help"
                  >
                    <Cloud size={15} className="text-sky-400 fill-white drop-shadow-[0_1px_2px_rgba(0,0,0,0.12)]" />
                  </span>
                )}
                {session.type === "group" && session.memberCount > 1 && (
                  <span className="ml-1 text-premium-text-tertiary font-normal">
                    ({session.memberCount})
                  </span>
                )}
              </h2>
            )}
            {!isFavoritesSession && !isDirectFriendSession && (
              <ContextUsagePill
                sessionId={sessionId}
                isRunning={
                  sessionRunningStates.get(sessionId)?.status === "generating" ||
                  Boolean(
                    allSessionMessages?.get(sessionId)?.some(
                      (message: any) => !message.isUser && message.sender !== "user" && message.isStreaming
                    )
                  )
                }
              />
            )}
          </div>
        </div>
        {showDirectSessionTabs && (
          <>
            <div className="h-5 w-px shrink-0 bg-premium-border/80 pointer-events-none" aria-hidden="true" />
            <div
              role="tablist"
              aria-label={`${session.name} 的会话`}
              className="flex min-w-0 flex-1 items-center gap-1 py-1 pr-1 [-webkit-app-region:no-drag]"
              style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
            >
              <div
                ref={sessionTabViewportRef}
                className="flex min-w-0 flex-1 items-center gap-1 overflow-hidden"
              >
                {visibleSessionTabs.map((candidate, index) => {
                  const isActive = candidate.id === sessionId;
                  const isEditing = candidate.id === editingSessionTabId;
                  const label = sessionTabTitle(candidate);
                  const unreadCount = isActive ? 0 : unreadCounts[candidate.id] || 0;
                  const nextCandidate = visibleSessionTabs[index + 1];
                  const showInactiveTabDivider =
                    !isActive &&
                    !!nextCandidate &&
                    nextCandidate.id !== sessionId;
                  const isCandidateGenerating = !isActive && (
                    sessionRunningStates.get(candidate.id)?.status === "generating" ||
                    Boolean(allSessionMessages?.get(candidate.id)?.some(
                      (message: any) => !message.isUser && message.sender !== "user" && message.isStreaming
                    ))
                  );
                  return (
                    <React.Fragment key={candidate.id}>
                      <div
                        className={`group flex h-8 min-w-[112px] max-w-[200px] shrink-0 items-center rounded-md border border-transparent transition-colors ${isActive
                            ? "bg-[color-mix(in_srgb,var(--color-primary)_15%,var(--color-background))] text-primary font-medium"
                            : "text-premium-text-tertiary hover:bg-primary/[0.06] hover:text-premium-text-primary"
                          }`}
                      >
                        {isEditing ? (
                          <input
                            autoFocus
                            value={editingSessionTabTitle}
                            onChange={(event) => setEditingSessionTabTitle(event.target.value)}
                            onBlur={() => saveSessionTabTitle(candidate.id, editingSessionTabTitle)}
                            onKeyDown={(event) => {
                              if (event.key === "Enter") {
                                event.currentTarget.blur();
                              } else if (event.key === "Escape") {
                                setEditingSessionTabId(null);
                                setEditingSessionTabTitle("");
                              }
                            }}
                            maxLength={SESSION_TAB_TITLE_MAX_LENGTH}
                            aria-label="会话主题"
                            className="h-full min-w-0 flex-1 bg-transparent px-2 text-sm outline-none"
                          />
                        ) : (
                          <button
                            type="button"
                            role="tab"
                            aria-selected={isActive}
                            onClick={() => handleSwitchSession(candidate.id)}
                            onDoubleClick={() => startSessionTabTitleEdit(candidate)}
                            title={label}
                            className="h-full min-w-0 flex-1 truncate px-2 text-left text-sm flex items-center gap-1 focus:outline-none"
                          >
                            <span className="truncate">{label}</span>
                            {((candidate.metadata as any)?.execution_mode === "cloud" || (candidate.metadata as any)?.executionMode === "cloud") && (
                              <Cloud size={12} className="text-sky-400 fill-white drop-shadow-[0_1px_1px_rgba(0,0,0,0.1)] shrink-0" title="云端模式" />
                            )}
                          </button>
                        )}
                        {isCandidateGenerating && (
                          <LoaderCircle
                            size={13}
                            aria-label="正在回复"
                            className="shrink-0 animate-spin text-primary"
                          />
                        )}
                        {unreadCount > 0 && (
                          <UnreadCountBadge
                            count={unreadCount}
                            className="h-4 min-w-4 shrink-0"
                          />
                        )}
                        <button
                          type="button"
                          onClick={() => closeSessionTab(candidate.id)}
                          title={`关闭 ${label}`}
                          aria-label={`关闭 ${label}`}
                          className={`mr-1 flex size-5 shrink-0 items-center justify-center rounded transition-colors ${isActive
                              ? "text-primary/70 hover:bg-primary/20 hover:text-primary"
                              : "text-premium-text-tertiary hover:bg-premium-border/70 hover:text-premium-text-primary sm:opacity-0 sm:group-hover:opacity-100 sm:focus:opacity-100"
                            }`}
                        >
                          <X size={13} />
                        </button>
                      </div>
                      {showInactiveTabDivider && (
                        <span
                          aria-hidden="true"
                          className="h-3.5 w-px shrink-0 bg-primary/15"
                        />
                      )}
                    </React.Fragment>
                  );
                })}
              </div>
              {overflowSessionTabs.length > 0 && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <button
                      ref={overflowTabsTriggerRef}
                      type="button"
                      onPointerDown={updateOverflowMenuGeometry}
                      className="flex size-8 shrink-0 items-center justify-center rounded-md text-premium-text-tertiary transition-colors hover:bg-primary/[0.06] hover:text-premium-text-primary data-[state=open]:bg-primary/[0.08] data-[state=open]:text-primary"
                      title={`更多会话（${overflowSessionTabs.length}）`}
                      aria-label={`更多会话（${overflowSessionTabs.length}）`}
                    >
                      <ChevronDown size={17} />
                    </button>
                  </DropdownMenuTrigger>
                  <SessionTabsDropdownContent
                    align="end"
                    sideOffset={8}
                    avoidCollisions={false}
                    style={{
                      width: overflowMenuGeometry.width ? `${overflowMenuGeometry.width}px` : undefined,
                      translate: overflowMenuGeometry.rightOffset
                        ? `${overflowMenuGeometry.rightOffset}px 0`
                        : undefined,
                    }}
                    className="max-w-[calc(100vw-1rem)] border-premium-border/80 bg-premium-bg-secondary p-0 shadow-2xl"
                  >
                    <div className="border-b border-premium-border/60 px-3 py-2.5">
                      <div className="flex items-center justify-between gap-3">
                        <span className="text-xs font-medium text-premium-text-primary">更多会话</span>
                        <span className="text-xs tabular-nums text-premium-text-tertiary">
                          {overflowSessionTabs.length}
                        </span>
                      </div>
                      <div className="nice-scrollbar mt-2 flex gap-1.5 overflow-x-auto pb-0.5">
                        {overflowProjectFilters.map((filter) => {
                          const isSelected = overflowProjectFilterId === filter.id;
                          return (
                            <button
                              key={filter.id}
                              type="button"
                              aria-pressed={isSelected}
                              title={filter.path || filter.label}
                              onClick={(event) => {
                                event.preventDefault();
                                setOverflowProjectFilterId(filter.id);
                              }}
                              className={`flex h-7 shrink-0 items-center gap-1 rounded-md border px-2 text-[11px] font-medium transition-colors ${isSelected
                                  ? "border-primary/30 bg-primary/10 text-primary"
                                  : "border-premium-border/70 text-premium-text-tertiary hover:bg-premium-bg-hover hover:text-premium-text-primary"
                                }`}
                            >
                              {filter.id !== "all" && <FolderOpen size={12} />}
                              <span className="max-w-28 truncate">{filter.label}</span>
                              <span className="tabular-nums opacity-65">{filter.count}</span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                    <div className="nice-scrollbar max-h-[min(420px,calc(100vh-9rem))] overflow-y-auto p-2">
                      {overflowSessionProjectGroups.map((project) => (
                        <section key={project.id} className="mb-2 last:mb-0" aria-label={`${project.label} 项目会话`}>
                          <div className="flex items-center gap-1.5 px-2 py-1">
                            <FolderOpen size={13} className="shrink-0 text-primary/80" />
                            <span className="min-w-0 flex-1 truncate text-[11px] font-medium text-premium-text-secondary">
                              {project.label}
                            </span>
                            <span className="shrink-0 text-[11px] tabular-nums text-premium-text-tertiary">
                              {project.sessions.length}
                            </span>
                          </div>
                          <div className="space-y-0.5">
                            {project.sessions.map((candidate) => {
                              const isSelected = candidate.id === sessionId;
                              const label = sessionTabTitle(candidate);
                              const unreadCount = unreadCounts[candidate.id] || 0;
                              const isCandidateGenerating =
                                sessionRunningStates.get(candidate.id)?.status === "generating" ||
                                Boolean(allSessionMessages?.get(candidate.id)?.some(
                                  (message: any) => !message.isUser && message.sender !== "user" && message.isStreaming
                                ));
                              return (
                                <button
                                  key={candidate.id}
                                  type="button"
                                  onClick={() => handleSwitchSession(candidate.id)}
                                  title={label}
                                  className={`flex w-full items-center gap-2 rounded-md px-2 py-2 text-left transition-colors ${isSelected
                                      ? "bg-primary/12 text-primary font-medium"
                                      : "hover:bg-premium-bg-hover text-premium-text-primary"
                                    } focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30`}
                                >
                                  <span className="min-w-0 flex-1 truncate text-sm">{label}</span>
                                  {isCandidateGenerating && (
                                    <LoaderCircle size={13} aria-label="正在回复" className="shrink-0 animate-spin text-primary" />
                                  )}
                                  {unreadCount > 0 && (
                                    <UnreadCountBadge count={unreadCount} className="h-4 min-w-4 shrink-0" />
                                  )}
                                </button>
                              );
                            })}
                          </div>
                        </section>
                      ))}
                    </div>
                  </SessionTabsDropdownContent>
                </DropdownMenu>
              )}
              <button
                type="button"
                onClick={handleCreateNewSession}
                className="flex size-8 shrink-0 items-center justify-center rounded-md text-premium-text-tertiary transition-colors hover:bg-premium-bg-hover hover:text-premium-text-primary"
                title="新建会话"
                aria-label="新建会话"
              >
                <Plus size={17} />
              </button>
            </div>
          </>
        )}
      </div>
      <div
        className="flex items-center gap-1 flex-shrink-0 [-webkit-app-region:no-drag]"
        style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
      >
        {!isFavoritesSession && !isDirectFriendSession && !showDirectSessionTabs && (
          <button
            onClick={handleCreateNewSession}
            className="size-8 flex items-center justify-center rounded-md hover:bg-premium-bg-hover transition-colors text-premium-text-tertiary hover:text-premium-text-primary [-webkit-app-region:no-drag]"
            style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
            title="新建会话"
            aria-label="新建会话"
          >
            <Plus size={18} />
          </button>
        )}
        <button
          onClick={openHeaderDetailsDrawer}
          className="size-8 flex items-center justify-center rounded-md hover:bg-premium-bg-hover transition-colors text-premium-text-tertiary hover:text-premium-text-primary [-webkit-app-region:no-drag]"
          style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
          title="打开聊天详情"
          aria-label="打开聊天详情"
        >
          <MoreVertical size={18} />
        </button>
      </div>
    </div>
  );
}

