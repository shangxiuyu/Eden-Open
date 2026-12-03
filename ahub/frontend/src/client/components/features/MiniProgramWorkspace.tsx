import React, { useEffect, useRef, useState } from "react";
import { X, RefreshCw, PanelLeftOpen, PanelRightOpen } from "lucide-react";
import { useEdenStore } from "~/store/useEdenStore";
import { wsClient } from "~/utils/WebSocketClient";
import { fetchMiniProgramCatalog } from "~/utils/miniProgramCatalog";
import { miniProgramIconSrc } from "~/utils/miniProgramIcons";
import { MiniProgramRunnerFrame, type MiniProgramRunnerFrameHandle } from "./MiniProgramRunnerFrame";

interface MiniProgramWorkspaceProps {
  appId: string;
  sessionId: string;
  onClose: () => void;
  dockSide?: "left" | "right";
  onDockChange?: (side: "left" | "right") => void;
  hideHeader?: boolean;
}

export const MiniProgramWorkspace: React.FC<MiniProgramWorkspaceProps> = ({
  appId,
  sessionId,
  onClose,
  dockSide = "right",
  onDockChange,
  hideHeader = false,
}) => {
  const runnerRef = useRef<MiniProgramRunnerFrameHandle>(null);
  const miniPrograms = useEdenStore((state) => state.miniPrograms);
  const setMiniPrograms = useEdenStore((state) => state.setMiniPrograms);
  const [isCatalogLoading, setIsCatalogLoading] = useState(false);
  
  const app = miniPrograms.find((p) => p.id === appId);
  const isLeftDock = dockSide === "left";

  useEffect(() => {
    if (app) return;

    setIsCatalogLoading(true);
    wsClient.getMiniPrograms();

    const controller = new AbortController();
    fetchMiniProgramCatalog(controller.signal)
      .then((apps) => {
        if (apps.length > 0) setMiniPrograms(apps);
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        console.warn("[MiniProgramWorkspace] failed to load mini programs", error);
      })
      .finally(() => {
        if (!controller.signal.aborted) setIsCatalogLoading(false);
      });

    return () => controller.abort();
  }, [app, setMiniPrograms]);

  const handleRefresh = () => {
    runnerRef.current?.refresh();
  };

  if (!app && isCatalogLoading) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center p-6 text-center">
        <RefreshCw size={18} className="mb-2 animate-spin text-premium-text-tertiary" />
        <p className="text-sm text-premium-text-secondary font-medium">正在打开小程序...</p>
      </div>
    );
  }

  if (!app) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center p-6 text-center">
        <p className="text-sm text-red-500 font-medium">未找到指定的小程序 ({appId})</p>
      </div>
    );
  }

  return (
    <div className="w-full h-full flex flex-col bg-premium-bg-main relative">
      {/* Header toolbar */}
      {!hideHeader && (
        <div className="h-14 sm:h-16 px-4 flex items-center justify-between border-b border-premium-border/50 bg-premium-bg-main/70 backdrop-blur-xl z-20">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 rounded-lg overflow-hidden flex-shrink-0 flex items-center justify-center bg-muted">
              <img
                src={miniProgramIconSrc(app)}
                alt={app.name || appId}
                className="w-full h-full object-cover"
              />
            </div>
            <div className="min-w-0">
              <h3 className="text-sm font-bold text-premium-text-primary truncate">{app.name}</h3>
            </div>
          </div>

          <div className="flex items-center space-x-1 flex-shrink-0">
            <button
              onClick={handleRefresh}
              className="w-8 h-8 flex items-center justify-center rounded-lg hover:bg-premium-bg-hover text-premium-text-secondary hover:text-premium-text-primary transition-all active:scale-95"
              title="重新加载"
            >
              <RefreshCw size={16} />
            </button>
            <button
              onClick={onClose}
              className="w-8 h-8 flex items-center justify-center rounded-lg hover:bg-premium-bg-hover text-premium-text-secondary hover:text-premium-text-primary transition-all active:scale-95"
              title="关闭工作区"
            >
              <X size={18} />
            </button>
          </div>
        </div>
      )}

      <div className="flex-1 w-full relative min-h-0 bg-premium-bg-secondary/30">
        <MiniProgramRunnerFrame
          ref={runnerRef}
          sessionId={sessionId}
          appId={appId}
          loadingText="正在启动沙箱容器..."
        />
      </div>
    </div>
  );
};
