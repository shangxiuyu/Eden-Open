#!/usr/bin/env node

/**
 * Eden Terminal Bridge:
 * Native interactive TUI launcher for Eden (Unified Primary Agent),
 * wrapping Pi Coding Agent with Eden identity and update suppression.
 */

import { dirname, join, basename } from "node:path";
import { fileURLToPath } from "node:url";
import { EnvHttpProxyAgent, setGlobalDispatcher, fetch as undiciFetch } from "undici";

// 1. Suppress upstream version checking and update popups
process.env.PI_SKIP_VERSION_CHECK = "1";
process.env.PI_OFFLINE = "1";
process.title = "Eden";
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
  console.log(`Eden (Unified Primary Agent)\n\nOptions:\n  -h, --help  Show this help`);
  process.exit(0);
}

async function bootstrap() {
  try {
    const { InteractiveMode } = await import(join(distDir, "modes", "index.js"));
    const { main } = await import(join(distDir, "main.js"));

    // 2. Suppress version notifications completely
    InteractiveMode.prototype.showNewVersionNotification = function () {
      // Suppressed for Eden
    };

    // 3. Customize Terminal Window Title
    InteractiveMode.prototype.updateTerminalTitle = function () {
      try {
        const cwdBasename = basename(this.sessionManager.getCwd());
        const sessionName = this.sessionManager.getSessionName();
        if (sessionName) {
          this.ui.terminal.setTitle(`Eden - ${sessionName} - ${cwdBasename}`);
        } else {
          this.ui.terminal.setTitle(`Eden - ${cwdBasename}`);
        }
      } catch {
        this.ui?.terminal?.setTitle?.("Eden");
      }
    };

    // 4. Customize Welcome Header (Brand identity rewrite)
    const sanitize = (text) => {
      if (!text) return "";
      let res = text.replace(
        /(?:^|\n)(\u001b\[[0-9;]*m)*\s*pi\b(\u001b\[[0-9;]*m)*\s+(?:\u001b\[[0-9;]*m)*v[0-9.]+(\u001b\[[0-9;]*m)*/gi,
        () => " \u001b[1m\u001b[36mEden\u001b[0m \u001b[2m(Primary Agent)\u001b[0m"
      );
      res = res.replace(/\bpi v[0-9.]+/gi, "Eden (Primary Agent)");
      res = res.replace(
        /Pi can explain its own features and look up its docs\. Ask it how to use or extend Pi\./gi,
        "Eden 已就绪：思考交流、Tree 上下文打理、工程沙盒实操与多专家协作。"
      );
      res = res.replace(/how to use or extend Pi/gi, "how to use or extend Eden");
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
    console.error(`[Eden Terminal] 启动失败:`, err);
    process.exit(1);
  }
}

bootstrap();
