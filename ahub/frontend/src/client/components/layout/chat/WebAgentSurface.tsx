import React, { useRef } from "react";
import type { AgentDefinition } from "@shared/types";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import { NativeWebHost, USE_NATIVE_VIEW, hasNativeViewApi, webAgentPartitionForUrl } from "../../common/NativeWebHost";

const DEBUG_AHUB_FRONTEND = import.meta.env.DEV && localStorage.getItem("ahub_debug_frontend") === "1";
const debugLog = (...args: any[]) => {
  if (DEBUG_AHUB_FRONTEND) console.log(...args);
};

export interface WebAgentSurfaceProps {
  webUrl: string;
  isElectron: boolean;
  preloadPath?: string;
  sessionAgentId?: string;
  directAgent?: AgentDefinition | null;
}

export function WebAgentSurface({
  webUrl,
  isElectron,
  preloadPath,
  sessionAgentId,
  directAgent,
}: WebAgentSurfaceProps) {
  const webviewRef = useRef<any>(null);

  const setupWebview = (node: any) => {
    if (!node) return;
    webviewRef.current = node;

    if (node.__listenersAttached) return;
    node.__listenersAttached = true;

    const injectHideHeader = () => {
      debugLog("[ChatWindow] Injecting hide header script into webview...");
      const hideCode = `
        (function() {
          function removeHeaders() {
            try {
              const hostname = window.location.hostname;
              const styleId = 'ahub-injected-style-js';
              if (!document.getElementById(styleId)) {
                const style = document.createElement('style');
                style.id = styleId;
                style.textContent = \`
                  header, nav, .ant-layout-header, [class*="ant-layout-header"] {
                    display: none !important;
                  }
                  .claude-header, [class*="ClaudeHeader"] {
                    display: none !important;
                  }
                  .qwen-header, .tongyi-header {
                    display: none !important;
                  }
                \`;
                document.documentElement.appendChild(style);
              }

              const selectors = [
                'header', 'nav', '[role="banner"]',
                'body > div', 'body > div > div', 'body > div > div > div',
                '#root > div', '#root > div > div', '#root > div > div > div',
                '#__next > div', '#__next > div > div', '#__next > div > div > div',
                '[class*="header" i]', '[class*="topbar" i]', '[class*="top-bar" i]'
              ];
              const elements = document.querySelectorAll(selectors.join(', '));
              elements.forEach(el => {
                if (el.id === styleId || el.tagName === 'SCRIPT' || el.tagName === 'STYLE') return;
                if (el === document.body || el === document.documentElement) return;
                
                const rect = el.getBoundingClientRect();
                if (
                  rect.top >= -5 && rect.top <= 15 &&
                  rect.width > window.innerWidth * 0.8 &&
                  rect.height >= 30 && rect.height <= 95
                ) {
                  if (el.querySelector('textarea, [contenteditable="true"]')) {
                    return;
                  }
                  const textContent = (el.textContent || '').trim();
                  if (textContent.length > 500) {
                    return;
                  }
                  if (el.style.display !== 'none') {
                    el.style.setProperty('display', 'none', 'important');
                  }
                }
              });

              if (hostname.includes('tongyi') || hostname.includes('qianwen') || hostname.includes('alicdn')) {
                const qwenSels = ['.ant-layout-header', '[class*="header-container" i]', '[class*="header" i]', 'header'];
                qwenSels.forEach(sel => {
                  document.querySelectorAll(sel).forEach(el => {
                    const rect = el.getBoundingClientRect();
                    if (rect.top >= -5 && rect.top <= 20 && rect.height > 30 && rect.height < 95 && rect.width > window.innerWidth * 0.7) {
                      if (el.style.display !== 'none' && !el.querySelector('textarea, [contenteditable="true"]')) {
                        el.style.setProperty('display', 'none', 'important');
                      }
                    }
                  });
                });
              }
            } catch (e) {
              console.error('[Ahub-JS] Error hiding header:', e);
            }
          }

          removeHeaders();
          setTimeout(removeHeaders, 100);
          setTimeout(removeHeaders, 300);
          setTimeout(removeHeaders, 600);
          setTimeout(removeHeaders, 1200);
          setTimeout(removeHeaders, 2500);
          
          if (!window.__ahubObserverAttached) {
            window.__ahubObserverAttached = true;
            const observer = new MutationObserver(removeHeaders);
            observer.observe(document.body, { childList: true, subtree: true });
          }
        })();
      `;
      node.executeJavaScript(hideCode).catch((err: any) => {
        console.warn("[Webview] executeJavaScript error:", err);
      });
    };

    node.addEventListener("dom-ready", injectHideHeader);
    node.addEventListener("did-stop-loading", injectHideHeader);
  };

  return (
    <div className="h-full w-full bg-premium-bg-main relative">
      {isElectron && USE_NATIVE_VIEW && hasNativeViewApi() ? (
        /* 新方案：原生 BrowserView 渲染官网（体感对标浏览器标签页，规避 <webview> 卡顿/层级问题） */
        <NativeWebHost url={webUrl} />
      ) : isElectron ? (
        /* 回退方案：<webview> 标签内嵌，同样可绕过 X-Frame-Options */
        <webview
          ref={setupWebview}
          src={webUrl}
          preload={preloadPath}
          partition={webAgentPartitionForUrl(webUrl, sessionAgentId)}
          className="w-full h-full border-none"
          style={{ width: "100%", height: "100%" }}
          allowpopups="true"
        />
      ) : (
        /* 浏览器模式：展示同源帧安全防护 Premium 提示页面 */
        <div className="w-full h-full flex items-center justify-center p-4 sm:p-8 overflow-y-auto">
          <div className="max-w-xl w-full p-6 sm:p-8 rounded-3xl bg-premium-bg-secondary/80 border border-premium-border/60 shadow-2xl backdrop-blur-3xl text-center space-y-6 sm:space-y-8 relative overflow-hidden">
            <div className="absolute -top-16 -right-16 w-36 h-36 rounded-full bg-primary/10 blur-3xl pointer-events-none" />
            <div className="absolute -bottom-16 -left-16 w-36 h-36 rounded-full bg-blue-500/10 blur-3xl pointer-events-none" />

            <div className="flex justify-center relative">
              <div className="w-20 h-20 rounded-2xl bg-premium-bg-main border border-premium-border flex items-center justify-center p-4 shadow-xl relative transform transition-transform hover:scale-105">
                <AgentAvatar
                  agentId={directAgent?.id}
                  agentType={directAgent?.type}
                  avatar={directAgent?.avatar}
                  name={directAgent?.name}
                  url={directAgent?.metadata?.url || webUrl}
                  size={80}
                  imageClassName="h-full w-full object-contain"
                  textClassName="text-4xl"
                />
                <span className="absolute -bottom-1.5 -right-1.5 flex h-5 w-5 items-center justify-center rounded-full bg-amber-500 shadow-md">
                  <svg className="w-3.5 h-3.5 text-white" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path>
                    <line x1="12" y1="9" x2="12" y2="13"></line>
                    <line x1="12" y1="17" x2="12.01" y2="17"></line>
                  </svg>
                </span>
              </div>
            </div>

            <div className="space-y-3">
              <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-[10px] font-bold bg-amber-500/10 border border-amber-500/20 text-amber-500 tracking-wider">
                ⚠️ 浏览器同源帧安全防护
              </div>
              <h3 className="text-xl sm:text-2xl font-extrabold tracking-tight text-premium-text-primary">
                在 Eden 中连接 {directAgent?.name || "官方网页"}
              </h3>
              <p className="text-xs sm:text-sm text-premium-text-secondary leading-relaxed max-w-md mx-auto">
                直接访问官网，畅享最优质的原厂 AI 助手。
              </p>
              <p className="text-[11px] text-premium-text-tertiary leading-relaxed bg-premium-bg-main/40 border border-premium-border/40 p-3 rounded-xl max-w-md mx-auto text-left">
                💡 <strong>为什么在此处无法直接显示？</strong><br />
                当前 AI 官网设置了严格的安全防护协议（<code>frame-ancestors</code> / <code>X-Frame-Options</code>）。标准浏览器出于账号安全策略，<strong>拒绝</strong>在网页框内以 iframe 形式加载此页面。<br />
                <strong>推荐解决方案</strong>：请使用 <strong>Eden 桌面客户端</strong>，我们将通过本地原生安全沙箱完美内嵌渲染官网！
              </p>
            </div>

            <div className="flex flex-col sm:flex-row gap-3 justify-center items-center">
              <button
                onClick={() => window.open(webUrl, "_blank", "noopener,noreferrer")}
                className="w-full sm:w-auto h-11 px-5 rounded-xl font-bold text-xs flex items-center justify-center gap-2 bg-primary text-primary-foreground shadow-lg shadow-primary/20 hover:opacity-90 active:scale-[0.98] transition-all shrink-0 cursor-pointer"
              >
                <span>直接在新窗口打开官网</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
