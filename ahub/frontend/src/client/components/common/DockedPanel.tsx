import { type ReactNode, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion } from "framer-motion";
import { cn } from "~/lib/utils";

export type DockedPanelMode = "embedded" | "left" | "right";

interface DockedPanelProps {
  isOpen: boolean;
  mode: DockedPanelMode;
  onClose: () => void;
  children: ReactNode;
  leftDockWidth?: number;
  storageKey?: string;
  defaultWidth?: number;
  minWidth?: number;
  maxWidthRatio?: number;
  className?: string;
}

export function DockedPanel({
  isOpen,
  mode,
  onClose,
  children,
  leftDockWidth,
  storageKey = "edenDockedPanelWidth",
  defaultWidth = 350,
  minWidth = 280,
  maxWidthRatio = 0.85,
  className,
}: DockedPanelProps) {
  const clampWidth = (width: number) => {
    if (typeof window === "undefined") return width;
    return Math.min(Math.max(width, minWidth), Math.round(window.innerWidth * maxWidthRatio));
  };
  const getStoredWidth = (key: string, defWidth: number, minW: number) => {
    if (typeof window === "undefined") return defWidth;
    const raw = localStorage.getItem(key);
    const saved = raw !== null ? Number(raw) : NaN;
    if (Number.isFinite(saved) && saved >= minW) {
      return clampWidth(saved);
    }
    // 兼容历史过渡：若工作区抽屉首次未设置，优先继承可能已经调整过的 sessionDetailsPanelWidth
    if (key === "sessionWorkspacePanelWidth") {
      const fallbackRaw = localStorage.getItem("sessionDetailsPanelWidth");
      const fallbackSaved = fallbackRaw !== null ? Number(fallbackRaw) : NaN;
      if (Number.isFinite(fallbackSaved) && fallbackSaved >= minW) {
        return clampWidth(fallbackSaved);
      }
    }
    return defWidth;
  };
  const [panelWidth, setPanelWidth] = useState(() => getStoredWidth(storageKey, defaultWidth, minWidth));
  const panelWidthRef = useRef(panelWidth);
  const [isResizing, setIsResizing] = useState(false);

  // 当 storageKey 变更时（例如从群详情切换至小程序/工作区），平滑切换为对应抽屉的记忆宽度
  useEffect(() => {
    if (typeof window === "undefined" || isResizing) return;
    const nextWidth = getStoredWidth(storageKey, defaultWidth, minWidth);
    setPanelWidth(nextWidth);
    panelWidthRef.current = nextWidth;
  }, [storageKey, minWidth, defaultWidth]);
  const isEmbedded = mode === "embedded";
  const isLeft = mode === "left";
  const effectiveWidth = isLeft && leftDockWidth && leftDockWidth > 0 ? leftDockWidth : panelWidth;

  const handleResizeStart = (event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    event.stopPropagation();
    setIsResizing(true);
    const previousCursor = document.body.style.cursor;
    const previousSelect = document.body.style.userSelect;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";

    const onMove = (moveEvent: PointerEvent) => {
      const rawWidth = isLeft ? moveEvent.clientX : window.innerWidth - moveEvent.clientX;
      const nextWidth = clampWidth(rawWidth);
      panelWidthRef.current = nextWidth;
      setPanelWidth(nextWidth);
    };
    const onUp = () => {
      document.removeEventListener("pointermove", onMove);
      document.removeEventListener("pointerup", onUp);
      document.body.style.cursor = previousCursor;
      document.body.style.userSelect = previousSelect;
      localStorage.setItem(storageKey, String(panelWidthRef.current));
      setIsResizing(false);
    };
    document.addEventListener("pointermove", onMove);
    document.addEventListener("pointerup", onUp);
  };

  const motionState = isEmbedded
    ? { opacity: 0, x: 0, scale: 1 }
    : { opacity: 1, x: isLeft ? "-100%" : "100%", scale: 1 };

  const panel = (
    <AnimatePresence>
      {isOpen && (
        <>
          {!isEmbedded && !isLeft && (
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="fixed inset-0 z-[60] bg-black/40 backdrop-blur-[2px]"
              onClick={onClose}
            />
          )}
          <motion.div
            key={mode}
            initial={motionState}
            animate={{ opacity: 1, x: 0, scale: 1 }}
            exit={motionState}
            transition={{ type: "spring", damping: 30, stiffness: 300 }}
            className={cn(
              "bg-background flex flex-col",
              isEmbedded && "h-full min-h-0 overflow-hidden border-r border-premium-border/50",
              isLeft && "fixed left-0 top-0 z-[80] h-full border-r border-premium-border/50 shadow-2xl",
              mode === "right" && "fixed right-0 top-0 z-[70] h-full border-l border-premium-border/50 shadow-2xl",
              className
            )}
            style={{
              backgroundColor: "var(--color-background)",
              ...(!isEmbedded ? { width: effectiveWidth } : {}),
            }}
          >
            {(mode === "right" || (isLeft && !(leftDockWidth && leftDockWidth > 0))) && (
              <div
                onPointerDown={handleResizeStart}
                title="拖拽调整宽度"
                className={cn(
                  "absolute top-0 z-[125] h-full w-3 cursor-col-resize",
                  isLeft ? "right-0 translate-x-1/2" : "left-0 -translate-x-1/2",
                  "after:absolute after:left-1/2 after:top-0 after:h-full after:w-px after:-translate-x-1/2 after:bg-border/60 after:opacity-0 after:transition-opacity",
                  isResizing ? "after:opacity-100" : "hover:after:opacity-80"
                )}
                style={{ touchAction: "none" }}
              />
            )}
            {isResizing && (
              <div className="fixed inset-0 z-[130] cursor-col-resize" style={{ touchAction: "none" }} />
            )}
            {children}
          </motion.div>
        </>
      )}
    </AnimatePresence>
  );

  if (!isEmbedded && typeof document !== "undefined") {
    return createPortal(panel, document.body);
  }

  return panel;
}
