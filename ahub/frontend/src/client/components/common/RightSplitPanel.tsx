import React, { type ReactNode } from "react";

interface RightSplitPanelProps {
  width: number;
  isResizing: boolean;
  onResizeStart: (event: React.PointerEvent<HTMLDivElement>) => void;
  children: ReactNode;
  className?: string;
}

export function RightSplitPanel({
  width,
  isResizing,
  onResizeStart,
  children,
  className = "",
}: RightSplitPanelProps) {
  return (
    <div className={`h-full flex flex-row shrink-0 relative ${className}`}>
      {/* 左侧边沿拖拽把手 */}
      <div
        onPointerDown={onResizeStart}
        className={`group relative z-30 h-full w-2 shrink-0 cursor-col-resize select-none bg-premium-bg-main transition-colors ${
          isResizing ? "bg-primary/15" : "hover:bg-primary/10"
        }`}
        style={{ touchAction: "none" }}
        title="向左拖拽放大，向右拖拽缩小"
      >
        <div
          className={`absolute left-1/2 top-0 h-full w-px -translate-x-1/2 transition-colors ${
            isResizing ? "bg-primary/80" : "bg-premium-border/80 group-hover:bg-primary/60"
          }`}
        />
      </div>

      {/* 工作区内容容器 */}
      <div
        className="h-full min-h-0 shrink-0 bg-background overflow-hidden relative flex flex-col border-l border-premium-border/40 select-text"
        style={{ width }}
      >
        {children}
      </div>
    </div>
  );
}
