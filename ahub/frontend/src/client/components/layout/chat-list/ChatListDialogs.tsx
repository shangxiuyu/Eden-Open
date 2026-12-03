import React from "react";
import type { Session } from "@shared/types";
import { Pin, PinOff, Trash2, User, Pencil } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { AgentProfileCardModal } from "../../modals/AgentProfileCardModal";
import { useEdenStore } from "~/store/useEdenStore";

export interface LongPressMenuState {
  x: number;
  y: number;
  sessionId: string;
}

export interface ChatListContextMenuProps {
  menu: LongPressMenuState | null;
  onClose: () => void;
  sessions: Session[];
  agents: any[];
  agentsById: Map<string, any>;
  pinnedSessionIdSet: Set<string>;
  isSessionPinned?: (session?: Session | null) => boolean;
  onTogglePin: (sessionId: string) => void;
  onOpenRename: (session: { id: string; name: string }) => void;
  onOpenDelete: (sessionId: string) => void;
  onViewProfile: (agentId: string, sessionId: string) => void;
}

export function ChatListContextMenu({
  menu,
  onClose,
  sessions,
  agents,
  agentsById,
  pinnedSessionIdSet,
  isSessionPinned,
  onTogglePin,
  onOpenRename,
  onOpenDelete,
  onViewProfile,
}: ChatListContextMenuProps) {
  if (!menu) return null;

  const contextSession = sessions.find((s) => s.id === menu.sessionId);
  const contextAgentId = contextSession
    ? (contextSession as any).agentId ||
    (contextSession as any).metadata?.agent_ids?.[0] ||
    agentsById.get(contextSession.id)?.id ||
    agents.find((a) => a.name === contextSession.name)?.id ||
    contextSession.id
    : null;
  const isGroup = contextSession?.type === "group";

  return (
    <>
      {/* 全局透明遮罩，点击立刻关闭小窗口 */}
      <div
        className="fixed inset-0 z-40 bg-transparent"
        onClick={onClose}
        onTouchStart={onClose}
      />

      <div
        className="fixed z-50 w-40 rounded-xl shadow-xl border border-premium-border/80 py-1.5 animate-in fade-in zoom-in-95 duration-150 ease-out backdrop-blur-md"
        style={{
          left: `${menu.x}px`,
          top: `${menu.y}px`,
          backgroundColor: "var(--color-popover)",
        }}
        onClick={(e) => e.stopPropagation()}
      >
        {/* 查看资料 (针对 AI / 单聊助手) */}
        {contextAgentId && !isGroup && (
          <button
            onClick={() => {
              onViewProfile(contextAgentId, menu.sessionId);
              onClose();
            }}
            className="w-full px-3 py-2 text-left text-xs font-medium text-premium-text-primary hover:bg-premium-bg-hover/50 flex items-center gap-2.5 transition-colors cursor-pointer"
          >
            <User className="size-3.5 text-primary" />
            查看资料
          </button>
        )}

        {/* 修改名称 */}
        <button
          onClick={() => {
            if (contextSession) {
              onOpenRename({ id: contextSession.id, name: contextSession.name });
            }
            onClose();
          }}
          className="w-full px-3 py-2 text-left text-xs font-medium text-premium-text-primary hover:bg-premium-bg-hover/50 flex items-center gap-2.5 transition-colors cursor-pointer"
        >
          <Pencil className="size-3.5 text-primary" />
          修改名称
        </button>

        {/* 置顶 / 取消置顶 */}
        {(() => {
          const isPinned = contextSession
            ? (isSessionPinned ? isSessionPinned(contextSession) : pinnedSessionIdSet.has(contextSession.id))
            : pinnedSessionIdSet.has(menu.sessionId);
          return (
            <button
              onClick={() => {
                onTogglePin(menu.sessionId);
                onClose();
              }}
              className="w-full px-3 py-2 text-left text-xs font-medium text-premium-text-primary hover:bg-premium-bg-hover/50 flex items-center gap-2.5 transition-colors cursor-pointer"
            >
              {isPinned ? (
                <>
                  <PinOff className="size-3.5 text-primary" />
                  取消置顶
                </>
              ) : (
                <>
                  <Pin className="size-3.5 text-primary" />
                  置顶聊天
                </>
              )}
            </button>
          );
        })()}

        {/* 分割线 */}
        <div className="h-px bg-premium-border/40 my-1 mx-2" />

        {/* 删除聊天 */}
        <button
          onClick={() => {
            const sid = menu.sessionId;
            onClose();
            onOpenDelete(sid);
          }}
          className="w-full px-3 py-2 text-left text-xs font-medium text-destructive hover:bg-destructive/10 flex items-center gap-2.5 transition-colors cursor-pointer"
        >
          <Trash2 size={13.5} />
          删除该聊天
        </button>
      </div>
    </>
  );
}

export interface ChatListRenameDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  sessionToRename: { id: string; name: string } | null;
  newSessionName: string;
  onNewSessionNameChange: (val: string) => void;
  onSubmit: (e: React.FormEvent) => void;
}

export function ChatListRenameDialog({
  open,
  onOpenChange,
  sessionToRename,
  newSessionName,
  onNewSessionNameChange,
  onSubmit,
}: ChatListRenameDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[360px] rounded-2xl p-5">
        <DialogHeader>
          <DialogTitle className="text-base font-semibold flex items-center gap-2">
            <Pencil className="size-4 text-primary" />
            修改聊天名称
          </DialogTitle>
          <DialogDescription className="text-xs text-premium-text-secondary pt-1 leading-5">
            修改当前会话或 AI 的显示备注名称
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={onSubmit} className="space-y-4 pt-2">
          <Input
            value={newSessionName}
            onChange={(e: React.ChangeEvent<HTMLInputElement>) =>
              onNewSessionNameChange(e.target.value)
            }
            placeholder="请输入新的名称"
            className="text-sm rounded-xl h-10"
            autoFocus
          />

          <DialogFooter className="flex gap-2 sm:gap-2 pt-1">
            <Button
              type="button"
              variant="outline"
              className="flex-1 rounded-xl h-9 bg-transparent hover:bg-premium-bg-hover text-premium-text-secondary"
              onClick={() => onOpenChange(false)}
            >
              取消
            </Button>
            <Button
              type="submit"
              disabled={!newSessionName.trim()}
              className="flex-1 rounded-xl h-9"
            >
              保存
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export interface ChatListDeleteDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
}

export function ChatListDeleteDialog({
  open,
  onOpenChange,
  onConfirm,
}: ChatListDeleteDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[360px] rounded-xl p-5">
        <DialogHeader>
          <DialogTitle className="text-base font-semibold flex items-center gap-2">
            <Trash2 className="size-4 text-destructive" />
            删除确认
          </DialogTitle>
          <DialogDescription className="text-sm pt-2 text-premium-text-secondary leading-6">
            确定删除此聊天室及其全部会话记录吗？此操作无法撤销。
          </DialogDescription>
        </DialogHeader>
        <DialogFooter className="mt-5 flex gap-2 sm:gap-2">
          <Button
            variant="outline"
            className="flex-1 rounded-lg h-9 bg-transparent hover:bg-premium-bg-hover text-premium-text-secondary"
            onClick={() => onOpenChange(false)}
          >
            取消
          </Button>
          <Button
            variant="destructive"
            className="flex-1 rounded-lg h-9"
            onClick={onConfirm}
          >
            确认删除
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export interface ChatListProfileModalProps {
  agentId: string | null;
  sessionId?: string;
  onClose: () => void;
}

export function ChatListProfileModal({
  agentId,
  sessionId,
  onClose,
}: ChatListProfileModalProps) {
  if (!agentId) return null;
  return (
    <AgentProfileCardModal
      agentId={agentId}
      onClose={onClose}
      currentSessionId={sessionId}
    />
  );
}
