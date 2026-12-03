import React from "react";
import type { Session } from "@shared/types";
import { Cloud } from "lucide-react";
import type { SessionRunningState } from "~/store/useEdenStore";
import { UnreadCountBadge } from "@/components/ui/UnreadCountBadge";
import { getDefaultUserAvatar, resolveUserAvatarUrl } from "~/constants/userAvatar";
import { SECRETARY_WITCH_HAT_AVATAR } from "~/constants/botAvatars";
import { AvatarImageOrText, GroupAvatar } from "./ChatListAvatars";
import { formatSessionListTime, getLatestPreviewLine, getSessionTimestamp } from "./ChatListTimeUtils";

export interface ChatListItemProps {
  session: Session;
  isActive: boolean;
  unreadCount: number;
  draft: string;
  runningState?: SessionRunningState | null;
  lastMsg: string;
  isPinned: boolean;
  isLast: boolean;
  agentsById: Map<string, any>;
  onSessionSelect: (sessionId: string) => void;
  onOpenContextMenu: (e: React.MouseEvent<HTMLDivElement>, sessionId: string) => void;
  avatarOnly?: boolean;
}

export const ChatListItem = React.memo(function ChatListItem({
  session,
  isActive,
  unreadCount,
  draft,
  runningState,
  lastMsg,
  isPinned,
  isLast,
  agentsById,
  onSessionSelect,
  onOpenContextMenu,
  avatarOnly = false,
}: ChatListItemProps) {
  let bgClass =
    "bg-transparent hover:bg-[color-mix(in_srgb,var(--color-primary)_6%,var(--color-background))] focus-visible:bg-[color-mix(in_srgb,var(--color-primary)_8%,var(--color-background))]";
  if (isActive) {
    bgClass =
      "bg-[color-mix(in_srgb,var(--color-primary)_13%,var(--color-background))] hover:bg-[color-mix(in_srgb,var(--color-primary)_15%,var(--color-background))]";
  } else if (isPinned) {
    bgClass =
      "bg-[color-mix(in_srgb,var(--color-foreground)_3%,var(--color-background))] hover:bg-[color-mix(in_srgb,var(--color-primary)_8%,var(--color-background))] focus-visible:bg-[color-mix(in_srgb,var(--color-primary)_8%,var(--color-background))]";
  }

  const handleSelect = () => {
    onSessionSelect(session.id);
    try {
      window.dispatchEvent(new CustomEvent("eden:session-selected", { detail: session.id }));
    } catch (_) {}
  };

  return (
    <div
      onClick={handleSelect}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          handleSelect();
        }
      }}
      role="button"
      tabIndex={0}
      title={avatarOnly ? session.name : undefined}
      aria-current={isActive ? "page" : undefined}
      onContextMenu={(e) => onOpenContextMenu(e, session.id)}
      className={`flex cursor-pointer group relative outline-none transition-[background-color,box-shadow] duration-150 ease-out motion-reduce:transition-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary/40 ${
        avatarOnly
          ? "min-h-[56px] items-center justify-center px-1.5 py-2"
          : "min-h-[64px] items-center px-3.5"
      } ${bgClass}`}
      style={{
        WebkitTouchCallout: "none",
        WebkitUserSelect: "none",
        userSelect: "none",
      }}
    >
      {/* Avatar */}
      <div className={`relative flex-shrink-0 ${avatarOnly ? "mr-0" : "mr-3"}`}>
        {unreadCount > 0 && (
          <UnreadCountBadge
            count={unreadCount}
            className="absolute -top-1.5 -right-1.5 z-10"
          />
        )}
        {session.type === "group" ||
        (session as any).metadata?.channel === "group" ||
        session.id.startsWith("grp_") ? (
          <GroupAvatar session={session} agentsById={agentsById} />
        ) : (
          <div className="size-[38px] rounded-lg overflow-hidden relative">
            {(() => {
              const isFriendDm =
                session.id.startsWith("friend_dm_") ||
                (session as any).metadata?.is_friend_chat ||
                (session as any).metadata?.channel === "friend_dm";
              const agentId =
                session.type === "group"
                  ? (session as any).memberIds?.[0]
                  : (session as any).agentId;

              const agent = agentsById.get(agentId);
              let avatar =
                agent?.avatar ||
                resolveUserAvatarUrl(session.avatar) ||
                (isFriendDm
                  ? getDefaultUserAvatar((session as any).metadata?.friend_user_id || session.id)
                  : "");

              if (
                session.name === "秘书" ||
                agentId?.includes("secretary") ||
                session.name?.includes("秘书")
              ) {
                avatar = SECRETARY_WITCH_HAT_AVATAR;
              } else if (
                session.name === "生活大管家" ||
                agentId?.includes("life-steward") ||
                session.name?.includes("生活大管家")
              ) {
                avatar = "/avatars/life-steward.png";
              }

              return (
                <AvatarImageOrText
                  agentId={agent?.id || agentId}
                  agentType={agent?.type}
                  avatar={avatar}
                  name={agent?.name || session.name}
                  url={agent?.metadata?.url}
                  size={38}
                  imageClassName="w-full h-full object-cover block"
                  textClassName="w-full h-full flex items-center justify-center text-[22px] text-premium-text-tertiary font-medium"
                />
              );
            })()}
          </div>
        )}
      </div>

      {/* Content */}
      {!avatarOnly && (
        <div
          className="flex-1 min-w-0 flex flex-col justify-center self-stretch py-2.5"
          style={{
            borderBottom:
              isLast || isActive
                ? "none"
                : "1px solid color-mix(in srgb, var(--color-border) 45%, transparent)",
          }}
        >
          <div className="flex justify-between items-baseline gap-2 mb-1">
            <div className="flex min-w-0 items-center">
              <h4 className="min-w-0 text-sm font-medium text-premium-text-primary truncate flex items-center gap-1">
                <span className="truncate">
                  {(() => {
                    if (session.type === "group" && session.name === "Group Chat") {
                      const memberNames = (session as any).memberIds
                        ?.map((id: string) => agentsById.get(id)?.name)
                        .filter(Boolean)
                        .join(", ");
                      return memberNames || session.name;
                    }
                    if (session.type !== "group") {
                      const agent = agentsById.get((session as any).agentId);
                      if (agent?.name) {
                        return agent.name;
                      }
                    }
                    return session.name;
                  })()}
                </span>
                {((session.metadata as any)?.execution_mode === "cloud" ||
                  (session.metadata as any)?.executionMode === "cloud") && (
                  <Cloud
                    size={13}
                    className="text-sky-400 shrink-0 fill-white drop-shadow-[0_1px_1px_rgba(0,0,0,0.1)]"
                    title="云端模式"
                  />
                )}
              </h4>
            </div>
            <span className="text-[9px] leading-none text-muted-foreground/75 flex-shrink-0 tabular-nums ml-auto select-none">
              {formatSessionListTime(getSessionTimestamp(session))}
            </span>
          </div>

          <p className="text-xs leading-[15px] text-[color-mix(in_srgb,var(--color-foreground)_52%,var(--color-background))] truncate pr-4">
            {runningState ? (
              <>
                <span className="text-amber-500 dark:text-amber-400 font-medium">
                  [AI 正在输入]
                </span>{" "}
                <span>{getLatestPreviewLine(runningState.previewText) || "..."}</span>
              </>
            ) : draft ? (
              <>
                <span className="text-destructive font-medium">[草稿]</span>{" "}
                <span>{draft}</span>
              </>
            ) : (
              lastMsg
            )}
          </p>
        </div>
      )}
    </div>
  );
});
