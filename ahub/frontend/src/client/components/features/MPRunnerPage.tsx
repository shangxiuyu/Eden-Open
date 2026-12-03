import React, { useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { MiniProgramRunnerFrame, MiniProgramRunnerFrameHandle } from "./MiniProgramRunnerFrame";
import { useEdenStore } from "~/store/useEdenStore";
import { fetchMiniProgramCatalog } from "~/utils/miniProgramCatalog";

export const MPRunnerPage: React.FC = () => {
  const { sessionId, appId } = useParams<{ sessionId: string; appId: string }>();
  const [searchParams] = useSearchParams();
  const isStandalone = searchParams.get("standalone") === "1";
  const runnerRef = useRef<MiniProgramRunnerFrameHandle>(null);
  const miniPrograms = useEdenStore((state) => state.miniPrograms);
  const setMiniPrograms = useEdenStore((state) => state.setMiniPrograms);
  const [isCatalogLoading, setIsCatalogLoading] = useState(false);
  const app = miniPrograms.find((item) => item.id === appId);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const isMac = typeof navigator !== "undefined" && navigator.platform.toUpperCase().indexOf("MAC") >= 0;
      const isReload =
        (isMac && e.metaKey && !e.altKey && e.key.toLowerCase() === "r") ||
        (!isMac && e.ctrlKey && !e.altKey && e.key.toLowerCase() === "r") ||
        e.key === "F5";
      if (isReload) {
        e.preventDefault();
        runnerRef.current?.refresh();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  useEffect(() => {
    if (!appId || app) return;

    const controller = new AbortController();
    setIsCatalogLoading(true);
    fetchMiniProgramCatalog(controller.signal)
      .then((apps) => {
        if (apps.length > 0) setMiniPrograms(apps);
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        console.warn("[MPRunnerPage] failed to load mini programs", error);
      })
      .finally(() => {
        if (!controller.signal.aborted) setIsCatalogLoading(false);
      });

    return () => controller.abort();
  }, [app, appId, setMiniPrograms]);

  if (!sessionId || !appId) {
    return (
      <div className="flex h-full w-full flex-col items-center justify-center bg-background p-6 font-bold text-destructive">
        参数错误：缺少 sessionId 或 appId
      </div>
    );
  }

  if (!app && isCatalogLoading) {
    return (
      <div className="flex h-full w-full items-center justify-center bg-background text-sm text-muted-foreground">
        正在加载小程序…
      </div>
    );
  }

  return (
    <div className="h-full w-full overflow-hidden bg-[#f8fafc] dark:bg-[#0b0f19] flex flex-col flex-1 min-h-0">
      {isStandalone && (
        <div className="h-8 w-full shrink-0 flex items-center justify-between px-3 pl-[76px] bg-background/90 backdrop-blur border-b border-border/30 select-none [-webkit-app-region:drag] z-10">
          <div className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground truncate">
            <span>{app?.name || appId}</span>
          </div>
        </div>
      )}
      {/* Main Mini Program Frame */}
      <div className="relative flex-1 min-h-0 w-full overflow-hidden bg-background">
        <MiniProgramRunnerFrame
          ref={runnerRef}
          sessionId={sessionId}
          appId={appId}
          className="h-full w-full"
        />
      </div>
    </div>
  );
};
