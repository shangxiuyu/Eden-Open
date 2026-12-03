import React from "react";
import { createPortal } from "react-dom";
import {
  Copy,
  Edit3,
  FilePlus,
  FolderPlus,
  Trash2,
  RefreshCw,
  AlertTriangle,
  Loader2,
} from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";

export type FsEntry = { name: string; is_dir: boolean; size: number };

export interface TreeContextMenuTarget {
  type: "item" | "blank";
  entry?: FsEntry;
  entryPath?: string;
  parentPath: string;
}

export interface TreeContextMenuState {
  visible: boolean;
  x: number;
  y: number;
  target: TreeContextMenuTarget;
}

export interface FsToastState {
  message: string;
  type?: "info" | "success" | "error";
}

export interface FsCreateDialogState {
  open: boolean;
  type: "file" | "dir";
  parentDir: string;
  name: string;
  error?: string;
  submitting?: boolean;
}

export interface FsRenameDialogState {
  open: boolean;
  targetPath: string;
  parentDir: string;
  oldName: string;
  newName: string;
  isDir: boolean;
  error?: string;
  submitting?: boolean;
}

export interface FsDeleteDialogState {
  open: boolean;
  targetPath: string;
  parentDir: string;
  name: string;
  isDir: boolean;
  submitting?: boolean;
}

export interface SessionFsDialogsProps {
  treeContextMenu: TreeContextMenuState | null;
  treeContextMenuRef: React.RefObject<HTMLDivElement | null>;
  setTreeContextMenu: (val: TreeContextMenuState | null) => void;
  handleCopyEntryPath: (path: string) => Promise<void>;
  openRenameDialog: (entry: FsEntry, entryPath: string, parentPath: string) => void;
  openCreateDialog: (type: "file" | "dir", parentPath: string) => void;
  openDeleteDialog: (entry: FsEntry, entryPath: string, parentPath: string) => void;
  refreshDirectory: (dir: string) => Promise<void>;
  fsToast: FsToastState | null;
  fsCreateDialog: FsCreateDialogState;
  setFsCreateDialog: React.Dispatch<React.SetStateAction<FsCreateDialogState>>;
  handleCreateSubmit: () => Promise<void>;
  fsRenameDialog: FsRenameDialogState;
  setFsRenameDialog: React.Dispatch<React.SetStateAction<FsRenameDialogState>>;
  handleRenameSubmit: () => Promise<void>;
  fsDeleteDialog: FsDeleteDialogState;
  setFsDeleteDialog: React.Dispatch<React.SetStateAction<FsDeleteDialogState>>;
  handleDeleteSubmit: () => Promise<void>;
  basename: (p: string) => string;
}

export function SessionFsDialogs({
  treeContextMenu,
  treeContextMenuRef,
  setTreeContextMenu,
  handleCopyEntryPath,
  openRenameDialog,
  openCreateDialog,
  openDeleteDialog,
  refreshDirectory,
  fsToast,
  fsCreateDialog,
  setFsCreateDialog,
  handleCreateSubmit,
  fsRenameDialog,
  setFsRenameDialog,
  handleRenameSubmit,
  fsDeleteDialog,
  setFsDeleteDialog,
  handleDeleteSubmit,
  basename,
}: SessionFsDialogsProps) {
  return (
    <>
      {/* 文件列表右键上下文菜单 */}
      {treeContextMenu?.visible && typeof document !== "undefined" && createPortal(
        <div
          ref={treeContextMenuRef}
          data-tree-context-menu
          style={{
            top: `${treeContextMenu.y}px`,
            left: `${treeContextMenu.x}px`,
          }}
          className="fixed z-[10000] w-44 rounded-lg border border-premium-border/80 bg-background/95 p-1 shadow-2xl backdrop-blur-md select-none text-xs text-premium-text-primary animate-in fade-in zoom-in-95 duration-75 pointer-events-auto"
          onClick={(e) => e.stopPropagation()}
          onContextMenu={(e) => {
            e.preventDefault();
            e.stopPropagation();
          }}
        >
          {treeContextMenu.target.type === "item" ? (
            <>
              <button
                type="button"
                onClick={() => handleCopyEntryPath(treeContextMenu.target.entryPath!)}
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
              >
                <Copy size={13} className="text-premium-text-tertiary" />
                <span>复制路径</span>
              </button>
              <button
                type="button"
                onClick={() =>
                  openRenameDialog(
                    treeContextMenu.target.entry!,
                    treeContextMenu.target.entryPath!,
                    treeContextMenu.target.parentPath
                  )
                }
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
              >
                <Edit3 size={13} className="text-premium-text-tertiary" />
                <span>重命名</span>
              </button>
              {treeContextMenu.target.entry?.is_dir && (
                <>
                  <div className="my-1 border-t border-premium-border/50" />
                  <button
                    type="button"
                    onClick={() => openCreateDialog("file", treeContextMenu.target.entryPath!)}
                    className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
                  >
                    <FilePlus size={13} className="text-premium-text-tertiary" />
                    <span>在此新建文件</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => openCreateDialog("dir", treeContextMenu.target.entryPath!)}
                    className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
                  >
                    <FolderPlus size={13} className="text-premium-text-tertiary" />
                    <span>在此新建文件夹</span>
                  </button>
                </>
              )}
              <div className="my-1 border-t border-premium-border/50" />
              <button
                type="button"
                onClick={() =>
                  openDeleteDialog(
                    treeContextMenu.target.entry!,
                    treeContextMenu.target.entryPath!,
                    treeContextMenu.target.parentPath
                  )
                }
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 text-red-500 hover:bg-red-500/10 transition-colors text-left font-medium"
              >
                <Trash2 size={13} />
                <span>删除</span>
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={() => openCreateDialog("file", treeContextMenu.target.parentPath)}
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
              >
                <FilePlus size={13} className="text-premium-text-tertiary" />
                <span>新建文件</span>
              </button>
              <button
                type="button"
                onClick={() => openCreateDialog("dir", treeContextMenu.target.parentPath)}
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
              >
                <FolderPlus size={13} className="text-premium-text-tertiary" />
                <span>新建文件夹</span>
              </button>
              <div className="my-1 border-t border-premium-border/50" />
              <button
                type="button"
                onClick={() => {
                  setTreeContextMenu(null);
                  refreshDirectory(treeContextMenu.target.parentPath);
                }}
                className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 hover:bg-primary/10 hover:text-primary transition-colors text-left"
              >
                <RefreshCw size={13} className="text-premium-text-tertiary" />
                <span>刷新目录</span>
              </button>
            </>
          )}
        </div>,
        document.body
      )}

      {/* 轻量 Toast 提示 */}
      {fsToast && typeof document !== "undefined" && createPortal(
        <div className="fixed bottom-6 left-1/2 -translate-x-1/2 z-[10001] flex items-center gap-2 rounded-lg border border-premium-border/80 bg-background/95 px-3.5 py-2 text-xs font-medium shadow-xl backdrop-blur-md select-none animate-in fade-in slide-in-from-bottom-2 duration-150">
          <span className={fsToast.type === "error" ? "text-red-500" : fsToast.type === "success" ? "text-emerald-500" : "text-primary"}>
            ●
          </span>
          <span className="text-premium-text-primary">{fsToast.message}</span>
        </div>,
        document.body
      )}

      {/* 新建文件 / 文件夹 对话框 */}
      <Dialog
        open={fsCreateDialog.open}
        onOpenChange={(open: boolean) => !fsCreateDialog.submitting && setFsCreateDialog((prev) => ({ ...prev, open }))}
      >
        <DialogContent className="w-[calc(100vw-2rem)] max-w-sm gap-0 overflow-hidden rounded-xl border-premium-border/70 bg-background p-0 shadow-2xl">
          <DialogHeader className="border-b border-premium-border/60 px-5 py-4 text-left">
            <DialogTitle className="flex items-center gap-2 text-[15px] font-semibold text-premium-text-primary">
              {fsCreateDialog.type === "file" ? <FilePlus size={16} className="text-primary" /> : <FolderPlus size={16} className="text-primary" />}
              {fsCreateDialog.type === "file" ? "新建文件" : "新建文件夹"}
            </DialogTitle>
            <DialogDescription className="mt-1 text-[12px] text-premium-text-tertiary truncate" title={fsCreateDialog.parentDir}>
              目标目录：{basename(fsCreateDialog.parentDir) || fsCreateDialog.parentDir}
            </DialogDescription>
          </DialogHeader>
          <div className="px-5 py-4 space-y-2">
            <input
              type="text"
              value={fsCreateDialog.name}
              onChange={(e) => setFsCreateDialog((prev) => ({ ...prev, name: e.target.value, error: undefined }))}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  handleCreateSubmit();
                }
              }}
              autoFocus
              placeholder={fsCreateDialog.type === "file" ? "例如：note.md" : "例如：new_folder"}
              maxLength={128}
              className="h-10 w-full rounded-md border border-premium-border/70 bg-premium-bg-secondary/45 px-3 text-sm text-premium-text-primary outline-none transition-[border-color,box-shadow] placeholder:text-premium-text-tertiary focus:border-primary/35 focus:ring-2 focus:ring-primary/10"
            />
            {fsCreateDialog.error && (
              <div className="text-[12px] text-red-500 flex items-center gap-1.5">
                <AlertTriangle size={13} />
                <span>{fsCreateDialog.error}</span>
              </div>
            )}
          </div>
          <div className="flex justify-end gap-2 border-t border-premium-border/60 px-5 py-3">
            <Button
              variant="ghost"
              size="sm"
              disabled={fsCreateDialog.submitting}
              className="h-8 rounded-md px-3 text-[12px] text-premium-text-secondary"
              onClick={() => setFsCreateDialog((prev) => ({ ...prev, open: false }))}
            >
              取消
            </Button>
            <Button
              size="sm"
              disabled={!fsCreateDialog.name.trim() || fsCreateDialog.submitting}
              className="h-8 rounded-md bg-premium-primary px-3 text-[12px] font-medium text-white hover:bg-premium-primary/95"
              onClick={handleCreateSubmit}
            >
              {fsCreateDialog.submitting ? <Loader2 size={13} className="animate-spin" /> : "确定"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* 重命名 对话框 */}
      <Dialog
        open={fsRenameDialog.open}
        onOpenChange={(open: boolean) => !fsRenameDialog.submitting && setFsRenameDialog((prev) => ({ ...prev, open }))}
      >
        <DialogContent className="w-[calc(100vw-2rem)] max-w-sm gap-0 overflow-hidden rounded-xl border-premium-border/70 bg-background p-0 shadow-2xl">
          <DialogHeader className="border-b border-premium-border/60 px-5 py-4 text-left">
            <DialogTitle className="flex items-center gap-2 text-[15px] font-semibold text-premium-text-primary">
              <Edit3 size={16} className="text-primary" />
              重命名{fsRenameDialog.isDir ? "文件夹" : "文件"}
            </DialogTitle>
            <DialogDescription className="mt-1 text-[12px] text-premium-text-tertiary truncate">
              原名称：{fsRenameDialog.oldName}
            </DialogDescription>
          </DialogHeader>
          <div className="px-5 py-4 space-y-2">
            <input
              type="text"
              value={fsRenameDialog.newName}
              onChange={(e) => setFsRenameDialog((prev) => ({ ...prev, newName: e.target.value, error: undefined }))}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  handleRenameSubmit();
                }
              }}
              autoFocus
              maxLength={128}
              className="h-10 w-full rounded-md border border-premium-border/70 bg-premium-bg-secondary/45 px-3 text-sm text-premium-text-primary outline-none transition-[border-color,box-shadow] placeholder:text-premium-text-tertiary focus:border-primary/35 focus:ring-2 focus:ring-primary/10"
            />
            {fsRenameDialog.error && (
              <div className="text-[12px] text-red-500 flex items-center gap-1.5">
                <AlertTriangle size={13} />
                <span>{fsRenameDialog.error}</span>
              </div>
            )}
          </div>
          <div className="flex justify-end gap-2 border-t border-premium-border/60 px-5 py-3">
            <Button
              variant="ghost"
              size="sm"
              disabled={fsRenameDialog.submitting}
              className="h-8 rounded-md px-3 text-[12px] text-premium-text-secondary"
              onClick={() => setFsRenameDialog((prev) => ({ ...prev, open: false }))}
            >
              取消
            </Button>
            <Button
              size="sm"
              disabled={!fsRenameDialog.newName.trim() || fsRenameDialog.submitting}
              className="h-8 rounded-md bg-premium-primary px-3 text-[12px] font-medium text-white hover:bg-premium-primary/95"
              onClick={handleRenameSubmit}
            >
              {fsRenameDialog.submitting ? <Loader2 size={13} className="animate-spin" /> : "确定"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      {/* 删除确认 对话框 */}
      <Dialog
        open={fsDeleteDialog.open}
        onOpenChange={(open: boolean) => !fsDeleteDialog.submitting && setFsDeleteDialog((prev) => ({ ...prev, open }))}
      >
        <DialogContent className="w-[calc(100vw-2rem)] max-w-sm gap-0 overflow-hidden rounded-xl border-premium-border/70 bg-background p-0 shadow-2xl">
          <DialogHeader className="border-b border-premium-border/60 px-5 py-4 text-left">
            <DialogTitle className="flex items-center gap-2 text-[15px] font-semibold text-red-500">
              <AlertTriangle size={16} />
              删除{fsDeleteDialog.isDir ? "文件夹" : "文件"}
            </DialogTitle>
            <DialogDescription className="mt-1 text-[12px] text-premium-text-tertiary">
              此操作不可逆，请谨慎操作。
            </DialogDescription>
          </DialogHeader>
          <div className="px-5 py-4">
            <p className="text-sm text-premium-text-primary leading-relaxed break-all">
              确定要永久删除 <span className="font-semibold text-red-500">{fsDeleteDialog.name}</span> 吗？
              {fsDeleteDialog.isDir && (
                <span className="block mt-1 text-xs text-red-400">该文件夹下的所有子文件和目录也将被一并删除！</span>
              )}
            </p>
          </div>
          <div className="flex justify-end gap-2 border-t border-premium-border/60 px-5 py-3">
            <Button
              variant="ghost"
              size="sm"
              disabled={fsDeleteDialog.submitting}
              className="h-8 rounded-md px-3 text-[12px] text-premium-text-secondary"
              onClick={() => setFsDeleteDialog((prev) => ({ ...prev, open: false }))}
            >
              取消
            </Button>
            <Button
              size="sm"
              disabled={fsDeleteDialog.submitting}
              className="h-8 rounded-md bg-red-500 hover:bg-red-600 px-3 text-[12px] font-medium text-white"
              onClick={handleDeleteSubmit}
            >
              {fsDeleteDialog.submitting ? <Loader2 size={13} className="animate-spin" /> : "确认删除"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

