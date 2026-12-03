import { type ReactNode } from "react";

interface LeftSplitPanelProps {
  width: number;
  isResizing: boolean;
  onResizeStart: (event: React.PointerEvent<HTMLDivElement>) => void;
  children: ReactNode;
}

export function LeftSplitPanel({ width, isResizing, onResizeStart, children }: LeftSplitPanelProps) {
  return (
    <>
      <div className="h-full min-h-0 shrink-0 bg-background" style={{ width }}>
        {children}
      </div>
      <div
        onPointerDown={onResizeStart}
        className={`group relative z-30 h-full w-2 shrink-0 cursor-col-resize bg-premium-bg-main transition-colors ${
          isResizing ? "bg-premium-primary/10" : "hover:bg-premium-bg-hover"
        }`}
        style={{ touchAction: "none" }}
        title="拖拽调整宽度"
      >
        <div className={`absolute left-1/2 top-0 h-full w-px -translate-x-1/2 transition-colors ${
          isResizing ? "bg-premium-primary/70" : "bg-premium-border/80 group-hover:bg-premium-primary/50"
        }`} />
      </div>
    </>
  );
}
