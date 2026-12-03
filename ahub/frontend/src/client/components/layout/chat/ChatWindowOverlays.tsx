import React from "react";
import { Star, CheckCheck, Copy, Quote, Trash2 } from "lucide-react";
import type { AgentDefinition, Message, Session } from "@shared/types";
import { RedPacketComposer } from "../../common/RedPacketComposer";

export interface ChatWindowOverlaysProps {
  actionMenu: { message: Message; x: number; y: number } | null;
  closeActionMenu: () => void;
  handleMenuFavorite: () => void;
  handleMenuMultiSelect: () => void;
  handleMenuCopy: () => void;
  handleMenuQuote: () => void;
  handleMenuDelete: () => void;
  showRedPacketComposer: boolean;
  setShowRedPacketComposer: (open: boolean) => void;
  session: Session;
  sessionId: string;
  isGroupChat: boolean;
  directAgentId?: string | null;
  agents: AgentDefinition[];
}

export function ChatWindowOverlays({
  actionMenu,
  closeActionMenu,
  handleMenuFavorite,
  handleMenuMultiSelect,
  handleMenuCopy,
  handleMenuQuote,
  handleMenuDelete,
  showRedPacketComposer,
  setShowRedPacketComposer,
  session,
  sessionId,
  isGroupChat,
  directAgentId,
  agents,
}: ChatWindowOverlaysProps) {
  return (
    <>
      {/* 消息操作菜单（PC 右键 / 移动端长按弹出） */}
      {actionMenu && (
        <div
          className="fixed inset-0 z-[100]"
          onClick={closeActionMenu}
          onContextMenu={(e) => {
            e.preventDefault();
            closeActionMenu();
          }}
        >
          <div
            className="absolute w-[168px] py-1.5 rounded-xl bg-popover/95 backdrop-blur-xl border border-premium-border shadow-2xl animate-in fade-in zoom-in-95 duration-150"
            style={{ left: actionMenu.x, top: actionMenu.y }}
            onClick={(e) => e.stopPropagation()}
            onMouseDown={(e) => e.preventDefault()}
          >
            {[
              { icon: Star, label: "收藏", onClick: handleMenuFavorite, danger: false },
              { icon: CheckCheck, label: "多选", onClick: handleMenuMultiSelect, danger: false },
              { icon: Copy, label: "复制", onClick: handleMenuCopy, danger: false },
              { icon: Quote, label: "引用", onClick: handleMenuQuote, danger: false },
              { icon: Trash2, label: "删除", onClick: handleMenuDelete, danger: true },
            ].map(({ icon: Icon, label, onClick, danger }) => (
              <button
                key={label}
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={(e) => {
                  e.stopPropagation();
                  onClick();
                }}
                className={`w-full flex items-center gap-3 px-4 py-2 text-sm transition-colors ${
                  danger
                    ? "text-red-500 hover:bg-red-500/10"
                    : "text-premium-text-primary hover:bg-premium-bg-hover"
                }`}
              >
                <Icon size={16} className={danger ? "text-red-500" : "text-premium-text-secondary"} />
                {label}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* 发红包弹窗（Token 红包，仿微信） */}
      {showRedPacketComposer &&
        (() => {
          const isFriendChat =
            (session?.type as any) === "direct_friend" ||
            (session as any)?.metadata?.kind === "friend_chat";
          let rpMembers: { id: string; name: string; avatar?: string }[] = [];
          if (isFriendChat) {
            const friendId =
              (session as any)?.metadata?.friendUserId ||
              (session as any)?.metadata?.friend_user_id ||
              (session as any)?.tenant_id;
            if (friendId) {
              rpMembers = [
                {
                  id: friendId,
                  name: session.name || "好友",
                  avatar: (session as any)?.avatar || undefined,
                },
              ];
            }
          } else {
            const memberIds: string[] = isGroupChat
              ? ((session as any)?.memberIds || [])
              : directAgentId
                ? [directAgentId]
                : [];
            rpMembers = memberIds
              .map((id) => {
                const a = agents.find((ag) => ag.id === id);
                return a ? { id: a.id, name: a.name, avatar: a.avatar } : null;
              })
              .filter(Boolean) as { id: string; name: string; avatar?: string }[];
          }
          return (
            <RedPacketComposer
              sessionId={sessionId}
              isGroup={isGroupChat}
              members={rpMembers}
              onClose={() => setShowRedPacketComposer(false)}
            />
          );
        })()}
    </>
  );
}

