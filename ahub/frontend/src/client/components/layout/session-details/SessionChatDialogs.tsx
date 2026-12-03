import React, { useRef } from "react";
import { Image as ImageIcon, X } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { CHAT_BACKGROUND_PRESETS } from "~/utils/chatBackgrounds";
import type { Session } from "@shared/types";

export interface SessionChatDialogsProps {
  session: Session;
  showBackgroundDialog: boolean;
  setShowBackgroundDialog: (open: boolean) => void;
  currentBackgroundUrl?: string;
  handleChatBgFileChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  handleSelectPresetBackground: (url: string) => void;
  handleClearChatBackground: () => void;
  showGroupNameDialog: boolean;
  setShowGroupNameDialog: (open: boolean) => void;
  groupName: string;
  setGroupName: (name: string) => void;
  handleSaveGroupName: () => void;
  showAnnouncementDialog: boolean;
  setShowAnnouncementDialog: (open: boolean) => void;
  announcementText: string;
  setAnnouncementText: (text: string) => void;
  currentAnnouncement: string;
  handleSaveAnnouncement: () => void;
}

export function SessionChatDialogs({
  session,
  showBackgroundDialog,
  setShowBackgroundDialog,
  currentBackgroundUrl,
  handleChatBgFileChange,
  handleSelectPresetBackground,
  handleClearChatBackground,
  showGroupNameDialog,
  setShowGroupNameDialog,
  groupName,
  setGroupName,
  handleSaveGroupName,
  showAnnouncementDialog,
  setShowAnnouncementDialog,
  announcementText,
  setAnnouncementText,
  currentAnnouncement,
  handleSaveAnnouncement,
}: SessionChatDialogsProps) {
  const chatBgFileInputRef = useRef<HTMLInputElement>(null);

  return (
    <>
      {/* 聊天背景设置 */}
      <Dialog open={showBackgroundDialog} onOpenChange={setShowBackgroundDialog}>
        <DialogContent
          hideClose
          className="w-[92vw] max-w-md gap-0 overflow-hidden rounded-2xl border-premium-border/70 bg-background p-0 shadow-2xl sm:max-w-lg"
        >
          <DialogHeader className="border-b border-premium-border/60 px-5 py-4 pr-12 text-left">
            <DialogTitle className="flex items-center gap-2 text-[16px] font-semibold text-premium-text-primary">
              <ImageIcon size={17} className="text-premium-text-secondary" />
              聊天背景
            </DialogTitle>
            <DialogDescription className="text-[12px] text-premium-text-tertiary">
              选择预设图片或上传本地图片
            </DialogDescription>
          </DialogHeader>

          <button
            type="button"
            aria-label="关闭"
            onClick={() => setShowBackgroundDialog(false)}
            className="absolute right-4 top-4 flex h-8 w-8 items-center justify-center rounded-md text-premium-text-tertiary transition-colors hover:bg-premium-bg-hover hover:text-premium-text-primary"
          >
            <X size={17} />
          </button>

          <div className="max-h-[60vh] overflow-y-auto p-4 nice-scrollbar">
            {currentBackgroundUrl && (
              <div className="mb-4 rounded-xl overflow-hidden border border-premium-border/60 aspect-video bg-premium-bg-secondary">
                <img src={currentBackgroundUrl} alt="" className="w-full h-full object-cover" />
              </div>
            )}

            <input
              type="file"
              accept="image/*"
              ref={chatBgFileInputRef}
              style={{ display: "none" }}
              onChange={handleChatBgFileChange}
            />
            <button
              type="button"
              onClick={() => chatBgFileInputRef.current?.click()}
              className="w-full mb-4 py-2.5 rounded-xl border border-dashed border-premium-border/70 text-sm text-premium-text-secondary hover:border-premium-primary/50 hover:text-premium-primary transition-colors flex items-center justify-center gap-2"
            >
              <ImageIcon size={16} />
              上传本地图片
            </button>

            <div className="grid grid-cols-3 gap-2">
              {CHAT_BACKGROUND_PRESETS.map((url) => (
                <button
                  key={url}
                  type="button"
                  onClick={() => handleSelectPresetBackground(url)}
                  className={`relative aspect-square rounded-lg overflow-hidden border-2 transition-all ${
                    currentBackgroundUrl === url
                      ? "border-primary"
                      : "border-transparent hover:border-premium-border"
                  }`}
                >
                  <img src={url} alt="" className="w-full h-full object-cover" />
                </button>
              ))}
            </div>

            {currentBackgroundUrl && (
              <button
                type="button"
                onClick={handleClearChatBackground}
                className="w-full mt-4 py-2.5 rounded-xl text-sm text-destructive hover:bg-destructive/10 transition-colors"
              >
                恢复默认
              </button>
            )}
          </div>
        </DialogContent>
      </Dialog>

      {/* 群聊名称对话框 */}
      <Dialog open={showGroupNameDialog} onOpenChange={setShowGroupNameDialog}>
        <DialogContent className="w-[calc(100vw-2rem)] max-w-sm gap-0 overflow-hidden rounded-xl border-premium-border/70 bg-background p-0 shadow-2xl">
          <DialogHeader className="border-b border-premium-border/60 px-5 py-4 text-left">
            <DialogTitle className="text-[16px] font-semibold text-premium-text-primary">
              修改群聊名称
            </DialogTitle>
            <DialogDescription className="mt-1 text-[12px] text-premium-text-tertiary">
              新名称会同步给该群聊的所有成员。
            </DialogDescription>
          </DialogHeader>
          <div className="px-5 py-4">
            <input
              type="text"
              value={groupName}
              onChange={(event) => setGroupName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  handleSaveGroupName();
                }
              }}
              autoFocus
              maxLength={64}
              aria-label="群聊名称"
              className="h-10 w-full rounded-md border border-premium-border/70 bg-premium-bg-secondary/45 px-3 text-sm text-premium-text-primary outline-none transition-[border-color,box-shadow] placeholder:text-premium-text-tertiary focus:border-primary/35 focus:ring-2 focus:ring-primary/10"
            />
          </div>
          <div className="flex justify-end gap-2 border-t border-premium-border/60 px-5 py-3">
            <Button
              variant="ghost"
              size="sm"
              className="h-8 rounded-md px-3 text-[12px] text-premium-text-secondary"
              onClick={() => setShowGroupNameDialog(false)}
            >
              取消
            </Button>
            <Button
              size="sm"
              disabled={!groupName.trim() || groupName.trim() === session.name}
              className="h-8 rounded-md bg-premium-primary px-3 text-[12px] font-medium text-white hover:bg-premium-primary/95"
              onClick={handleSaveGroupName}
            >
              保存
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* 编辑群公告 */}
      <Dialog open={showAnnouncementDialog} onOpenChange={setShowAnnouncementDialog}>
        <DialogContent className="w-[calc(100vw-2rem)] max-w-sm gap-0 overflow-hidden rounded-xl border-premium-border/70 bg-background p-0 shadow-2xl">
          <DialogHeader className="border-b border-premium-border/60 px-5 py-4 text-left">
            <DialogTitle className="text-[16px] font-semibold text-premium-text-primary">
              编辑群公告
            </DialogTitle>
          </DialogHeader>
          <div className="px-5 py-4">
            <textarea
              value={announcementText}
              onChange={(event) => setAnnouncementText(event.target.value)}
              placeholder="设置群公告，让 Agent 了解群聊目标任务..."
              rows={5}
              autoFocus
              aria-label="群公告"
              className="w-full resize-none rounded-md border border-premium-border/70 bg-premium-bg-secondary/45 px-3 py-2.5 text-sm text-premium-text-primary outline-none transition-[border-color,box-shadow] placeholder:text-premium-text-tertiary focus:border-primary/35 focus:ring-2 focus:ring-primary/10"
            />
          </div>
          <div className="flex justify-end gap-2 border-t border-premium-border/60 px-5 py-3">
            <Button
              variant="ghost"
              size="sm"
              className="h-8 rounded-md px-3 text-[12px] text-premium-text-secondary"
              onClick={() => {
                setAnnouncementText(currentAnnouncement);
                setShowAnnouncementDialog(false);
              }}
            >
              取消
            </Button>
            <Button
              size="sm"
              className="h-8 rounded-md bg-premium-primary px-3 text-[12px] font-medium text-white hover:bg-premium-primary/95"
              onClick={handleSaveAnnouncement}
            >
              保存
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

