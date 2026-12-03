import React from "react";
import ReactDOM from "react-dom/client";
import { MotionConfig } from "framer-motion";
import App from "./App.jsx";
import "./index.css";

const reloadOnStaleAsset = (event: Event) => {
  const target = event.target as HTMLElement | null;
  const src = target instanceof HTMLScriptElement
    ? target.src
    : target instanceof HTMLLinkElement
      ? target.href
      : "";
  if (!src || !src.includes("/assets/")) return;
  const key = "ahub_asset_reload_once";
  if (sessionStorage.getItem(key) === "1") return;
  sessionStorage.setItem(key, "1");
  window.location.reload();
};

window.addEventListener("error", reloadOnStaleAsset, true);
window.addEventListener("vite:preloadError", () => {
  const key = "ahub_asset_reload_once";
  if (sessionStorage.getItem(key) === "1") return;
  sessionStorage.setItem(key, "1");
  window.location.reload();
});
window.setTimeout(() => sessionStorage.removeItem("ahub_asset_reload_once"), 2000);

class AppErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { error: Error | null }
> {
  state = { error: null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error) {
    console.error("[Eden] UI crashed:", error);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="min-h-screen w-full flex items-center justify-center bg-background text-foreground px-6">
          <div className="max-w-sm rounded-xl border border-border bg-card p-5 shadow-sm">
            <div className="text-base font-semibold">页面加载出了点问题</div>
            <div className="mt-2 text-sm text-muted-foreground">
              可能是资源已更新或某个模块加载失败。刷新后通常就能恢复。
            </div>
            <button
              type="button"
              className="mt-4 h-9 rounded-lg bg-primary px-4 text-sm font-semibold text-primary-foreground"
              onClick={() => window.location.reload()}
            >
              刷新页面
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <MotionConfig reducedMotion="user">
      <AppErrorBoundary>
        <App />
      </AppErrorBoundary>
    </MotionConfig>
  </React.StrictMode>
);
