#!/usr/bin/env node

/**
 * Adam Terminal Bridge:
 * Native interactive TUI launcher for Adam (Eden Pioneer Agent),
 * wrapping Pi Coding Agent with branded identity and update suppression.
 */

import { dirname, join, basename } from "node:path";
import { fileURLToPath } from "node:url";
import { EnvHttpProxyAgent, setGlobalDispatcher, fetch as undiciFetch } from "undici";

// 1. Suppress upstream version checking and update popups
process.env.PI_SKIP_VERSION_CHECK = "1";
process.env.PI_OFFLINE = "1";
process.title = "Adam";
process.env.PI_CODING_AGENT = "true";
process.emitWarning = () => {};

// Configure undici proxy/dispatcher just like upstream cli.js
const dispatcher = new EnvHttpProxyAgent({ bodyTimeout: 0, headersTimeout: 0 });
setGlobalDispatcher(dispatcher);
const fetchWithDispatcher = undiciFetch;
globalThis.fetch = (input, init) =>
  fetchWithDispatcher(input, {
    ...init,
    dispatcher,
  });

const runtimeDir = dirname(fileURLToPath(import.meta.url));
const distDir = join(runtimeDir, "node_modules", "@earendil-works", "pi-coding-agent", "dist");

if (process.argv.slice(2).some((arg) => arg === "--help" || arg === "-h")) {
  console.log(`Adam (Eden Pioneer Agent)\n\nOptions:\n  -h, --help  Show this help`);
  process.exit(0);
}

async function bootstrap() {
  try {
    const { InteractiveMode } = await import(join(distDir, "modes", "index.js"));
    const { main } = await import(join(distDir, "main.js"));

    // 2. Suppress version notifications completely
    InteractiveMode.prototype.showNewVersionNotification = function () {
      // Suppressed for Adam
    };

    // 3. Customize Terminal Window Title
    InteractiveMode.prototype.updateTerminalTitle = function () {
      try {
        const cwdBasename = basename(this.sessionManager.getCwd());
        const sessionName = this.sessionManager.getSessionName();
        if (sessionName) {
          this.ui.terminal.setTitle(`Adam - ${sessionName} - ${cwdBasename}`);
        } else {
          this.ui.terminal.setTitle(`Adam - ${cwdBasename}`);
        }
      } catch {
        this.ui?.terminal?.setTitle?.("Adam");
      }
    };

    // 4. Customize Welcome Header (Brand identity rewrite)
    const sanitize = (text) => {
      if (!text) return "";
      let res = text.replace(
        /(?:^|\n)(\u001b\[[0-9;]*m)*\s*pi\b(\u001b\[[0-9;]*m)*\s+(?:\u001b\[[0-9;]*m)*v[0-9.]+(\u001b\[[0-9;]*m)*/gi,
        () => " \u001b[1m\u001b[36mAdam\u001b[0m \u001b[2m(Eden Pioneer Agent)\u001b[0m"
      );
      res = res.replace(/\bpi v[0-9.]+/gi, "Adam (Eden Pioneer Agent)");
      res = res.replace(
        /Pi can explain its own features and look up its docs\. Ask it how to use or extend Pi\./gi,
        "Adam 已就绪：探索全网一手情报，开辟本地工程沙盒，研操自闭环。"
      );
      res = res.replace(/how to use or extend Pi/gi, "how to use or extend Adam");
      return res;
    };

    const origInit = InteractiveMode.prototype.init;
    InteractiveMode.prototype.init = async function (...args) {
      await origInit.apply(this, args);
      if (this.builtInHeader) {
        const origCollapsed = this.builtInHeader.getCollapsedText;
        const origExpanded = this.builtInHeader.getExpandedText;
        if (typeof origCollapsed === "function") {
          this.builtInHeader.getCollapsedText = () => sanitize(origCollapsed());
        }
        if (typeof origExpanded === "function") {
          this.builtInHeader.getExpandedText = () => sanitize(origExpanded());
        }
        if (typeof this.builtInHeader.setText === "function") {
          this.builtInHeader.setText(sanitize(this.builtInHeader.text));
        }
        this.ui?.requestRender?.();
      }
    };

    // Launch main CLI loop with passed arguments
    await main(process.argv.slice(2));
  } catch (err) {
    console.error(`[Adam Terminal] 启动失败:`, err);
    process.exit(1);
  }
}

bootstrap();
