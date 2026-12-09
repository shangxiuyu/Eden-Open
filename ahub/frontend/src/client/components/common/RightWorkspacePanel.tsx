import React, { type ReactNode, useRef } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Maximize2, Minimize2, X } from "lucide-react";
import { cn } from "@/lib/utils";

export interface RightWorkspaceTabItem {
  id: string;
  title: string;
  tooltip?: string;
  icon?: ReactNode;
  actions?: ReactNode;
}

interface RightWorkspacePanelProps {
  isOpen: boolean;
  tabs: RightWorkspaceTabItem[];
  activeTabId: string | null;
  onSelectTab: (tabId: string) => void;
  onCloseTab: (tabId: string) => void;
  onCloseAll: () => void;
  width: number;
  isResizing: boolean;
  onResizeStart: (event: React.PointerEvent<HTMLDivElement>) => void;
  isMaximized: boolean;
  onToggleMaximize: () => void;
  children: ReactNode;
  className?: string;
}

const EASE_OUT_EXPO: [number, number, number, number] = [0.22, 1, 0.36, 1];
const RESIZE_HANDLE_WIDTH = 8;

export function RightWorkspacePanel({
  isOpen,
  tabs,
  activeTabId,
  onSelectTab,
  onCloseTab,
  onCloseAll,
  width,
  isResizing,
  onResizeStart,
  isMaximized,
  onToggleMaximize,
  children,
  className = "",
}: RightWorkspacePanelProps) {
  // 关闭退场动画期间保留最后一次内容快照，避免面板还没滑出内容先瞬间变白
  const lastSnapshotRef = useRef<{
    tabs: RightWorkspaceTabItem[];
    activeTabId: string | null;
    children: ReactNode;
  }>({ tabs, activeTabId, children });

  const shouldShow = isOpen && tabs.length > 0;
  if (shouldShow) {
    lastSnapshotRef.current = { tabs, activeTabId, children };
  }

  const displayTabs = shouldShow ? tabs : lastSnapshotRef.current.tabs;
  const displayActiveTabId = shouldShow ? activeTabId : lastSnapshotRef.current.activeTabId;
  const displayChildren = shouldShow ? children : lastSnapshotRef.current.children;

  const activeTab = displayTabs.find((t) => t.id === displayActiveTabId) || displayTabs[0];
  const hasMultipleTabs = displayTabs.length > 1;
  const totalSplitWidth = width + RESIZE_HANDLE_WIDTH;

  return (
    <AnimatePresence initial={false}>
      {shouldShow && (
        <motion.div
          key="right-workspace-panel"
          initial={
            isMaximized
              ? { opacity: 0, scale: 0.99 }
              : { width: 0, opacity: 0 }
          }
          animate={
            isMaximized
              ? { opacity: 1, scale: 1 }
              : { width: totalSplitWidth, opacity: 1 }
          }
          exit={
            isMaximized
              ? { opacity: 0, scale: 0.99, transition: { duration: 0.16, ease: EASE_OUT_EXPO } }
              : { width: 0, opacity: 0, transition: { duration: 0.2, ease: EASE_OUT_EXPO } }
          }
          transition={
            isResizing
              ? { duration: 0 }
              : {
                  width: { duration: 0.26, ease: EASE_OUT_EXPO },
                  opacity: { duration: 0.18, ease: "easeOut" },
                  scale: { duration: 0.2, ease: EASE_OUT_EXPO },
                }
          }
          className={cn(
            "h-full flex flex-row shrink-0 bg-background overflow-hidden",
            isMaximized ? "absolute inset-0 z-40 w-full" : "relative z-20",
            className
          )}
        >
          {/* 左侧边沿拖拽把手（非最大化时可用） */}
          {!isMaximized && (
            <div
              onPointerDown={onResizeStart}
              className={cn(
                "group relative z-30 h-full w-2 shrink-0 cursor-col-resize select-none bg-premium-bg-main transition-colors",
                isResizing ? "bg-primary/15" : "hover:bg-primary/10"
              )}
              style={{ touchAction: "none" }}
              title="向左拖拽放大，向右拖拽缩小"
            >
              <div
                className={cn(
                  "absolute left-1/2 top-0 h-full w-px -translate-x-1/2 transition-colors",
                  isResizing
                    ? "bg-primary/80"
                    : "bg-premium-border/80 group-hover:bg-primary/60"
                )}
              />
            </div>
          )}

          {/* 工作区主容器：固定宽度避免开合过程中内部文本重排抖动，叠加轻盈水平位移动效 */}
          <motion.div
            initial={isMaximized ? { x: 0 } : { x: 20 }}
            animate={{ x: 0 }}
            exit={isMaximized ? { x: 0 } : { x: 16 }}
            transition={
              isResizing
                ? { duration: 0 }
                : { duration: 0.24, ease: EASE_OUT_EXPO }
            }
            className={cn(
              "h-full min-h-0 bg-background overflow-hidden relative flex flex-col select-text",
              isMaximized
                ? "flex-1 w-full"
                : "shrink-0 border-l border-premium-border/40"
            )}
            style={isMaximized ? undefined : { width }}
          >
            {/* 统一顶部标签栏（高度 h-14，与左侧会话栏和中间聊天顶栏严格对齐） */}
            <div
              className="h-14 px-3 border-b border-premium-border/60 bg-premium-bg-main flex items-center justify-between gap-2 shrink-0 select-none [-webkit-app-region:drag]"
              style={{ WebkitAppRegion: "drag" } as React.CSSProperties}
            >
              <div
                role="tablist"
                className="flex items-center gap-1 min-w-0 flex-1 overflow-x-auto no-scrollbar [-webkit-app-region:no-drag]"
                style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
              >
                {displayTabs.map((tab) => {
                  const isActive = tab.id === activeTab?.id;
                  return (
                    <div
                      key={tab.id}
                      role="tab"
                      aria-selected={isActive}
                      title={tab.tooltip || tab.title}
                      onClick={() => onSelectTab(tab.id)}
                      onAuxClick={(event) => {
                        if (event.button === 1) {
                          event.preventDefault();
                          onCloseTab(tab.id);
                        }
                      }}
                      className={cn(
                        "group relative flex items-center gap-1.5 h-8 px-2.5 rounded-md text-[13px] transition-colors cursor-pointer shrink-0 max-w-[180px]",
                        hasMultipleTabs
                          ? isActive
                            ? "text-foreground font-medium"
                            : "text-muted-foreground hover:text-foreground hover:bg-muted/40"
                          : "text-foreground font-medium px-1.5"
                      )}
                    >
                      {hasMultipleTabs && isActive && (
                        <motion.span
                          layoutId="right-workspace-active-tab-pill"
                          transition={{ duration: 0.2, ease: EASE_OUT_EXPO }}
                          className="absolute inset-0 rounded-md bg-muted/75 -z-0"
                        />
                      )}
                      {tab.icon && (
                        <span className="relative z-10 shrink-0 flex items-center">
                          {tab.icon}
                        </span>
                      )}
                      <span className="relative z-10 truncate">{tab.title}</span>
                      {hasMultipleTabs && (
                        <button
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation();
                            onCloseTab(tab.id);
                          }}
                          title={`关闭 ${tab.title}`}
                          className={cn(
                            "relative z-10 ml-0.5 p-0.5 rounded transition-colors shrink-0",
                            isActive
                              ? "text-muted-foreground/75 hover:text-foreground hover:bg-muted"
                              : "opacity-0 group-hover:opacity-100 text-muted-foreground hover:text-foreground hover:bg-muted"
                          )}
                        >
                          <X size={12} />
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>

              {/* 右侧统一动作组：当前标签专属动作 + 最大化/还原 + 关闭 */}
              <div
                className="flex items-center gap-0.5 shrink-0 [-webkit-app-region:no-drag]"
                style={{ WebkitAppRegion: "no-drag" } as React.CSSProperties}
              >
                {activeTab?.actions}
                <button
                  type="button"
                  onClick={onToggleMaximize}
                  title={isMaximized ? "还原侧栏宽度" : "最大化工作区"}
                  className="w-8 h-8 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-accent transition-colors active:scale-95"
                >
                  {isMaximized ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
                </button>
                <button
                  type="button"
                  onClick={hasMultipleTabs ? onCloseAll : () => activeTab && onCloseTab(activeTab.id)}
                  title={hasMultipleTabs ? "关闭全部工作区标签" : "关闭工作区"}
                  className="w-8 h-8 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-accent transition-colors active:scale-95"
                >
                  <X size={16} />
                </button>
              </div>
            </div>

            {/* 激活标签页内容区 */}
            <motion.div
              key={activeTab?.id || "empty"}
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.14, ease: "easeOut" }}
              className="flex-1 min-h-0 relative overflow-hidden flex flex-col"
            >
              {displayChildren}
            </motion.div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
