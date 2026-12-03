import { useEffect, useRef, useState } from "react";
import { RotateCcw } from "lucide-react";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import "@xterm/xterm/css/xterm.css";
import "./PtyTerminal.css";
import { wsClient } from "../../utils/WebSocketClient";
import { useThemeStore } from "~/store/themeStore";

// 与 MessageContent 的代码高亮同一套明暗判定：dark/desert 为暗，其余为亮
const DARK_XTERM_BASE = {
    foreground: "#e6edf3",
    cursor: "#58a6ff",
    selectionBackground: "#264f78",
};

const DARK_FALLBACK_BG = "#1e1e1e";
const TERMINAL_FONT_FAMILY =
    '"Eden Terminal", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';

function hexIsDark(c: string): boolean {
    const m = /^#([0-9a-f]{6})$/i.exec(c.trim());
    if (!m) return false;
    const n = parseInt(m[1], 16);
    const r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 128;
}

// 终端底色跟随 App 当前主题的 --color-background（dark/desert 各有暗底），
// 与页面融为一体；darkOnly 在亮色主题下强制暗色时该变量是亮色，用固定兜底。
// 注意：主题 class 挂在 body 上（App.jsx），从 documentElement 读只会拿到
// :root 的 desert 默认值
function resolveDarkBg(): string {
    const v = getComputedStyle(document.body)
        .getPropertyValue("--color-background");
    return hexIsDark(v) ? v.trim() : DARK_FALLBACK_BG;
}

const darkXtermTheme = () => ({ ...DARK_XTERM_BASE, background: resolveDarkBg() });

const LIGHT_XTERM_THEME = {
    background: "#ffffff",
    foreground: "#1f2328",
    cursor: "#0969da",
    cursorAccent: "#ffffff",
    selectionBackground: "#b6d7ff",
    // 亮底下默认 ANSI 太刺眼/太淡的几个色位，换成 GitHub Light 系
    black: "#24292f",
    red: "#cf222e",
    green: "#116329",
    yellow: "#953800",
    blue: "#0969da",
    magenta: "#8250df",
    cyan: "#1b7c83",
    white: "#6e7781",
    brightBlack: "#57606a",
    brightRed: "#a40e26",
    brightGreen: "#1a7f37",
    brightYellow: "#633c01",
    brightBlue: "#218bff",
    brightMagenta: "#a475f9",
    brightCyan: "#3192aa",
    brightWhite: "#8c959f",
};

interface PtyTerminalProps {
    sessionId: string;
    agentName?: string;
    /** 该 CLI 的浅色形态不可用（如 MiMo），终端固定走暗色 */
    darkOnly?: boolean;
}

function b64ToBytes(b64: string): Uint8Array {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes;
}

function strToB64(s: string): string {
    const bytes = new TextEncoder().encode(s);
    let bin = "";
    bytes.forEach((b) => (bin += String.fromCharCode(b)));
    return btoa(bin);
}

/**
 * Real interactive terminal for CLI agents (claude/codex/gemini...).
 * Bridges xterm.js to a server-side PTY running the agent's native TUI,
 * resuming the same conversation as chat mode where the CLI supports it.
 * No chrome while running — only a slim banner on exit/error with restart.
 * Unmounting (switching chats) detaches; the process is killed when the
 * 终端模式 switch is turned off.
 */
export function PtyTerminal({ sessionId, darkOnly }: PtyTerminalProps) {
    const containerRef = useRef<HTMLDivElement>(null);
    const termRef = useRef<Terminal | null>(null);
    const fitRef = useRef<FitAddon | null>(null);
    const [isMobile, setIsMobile] = useState(
        () => typeof window !== "undefined" && window.matchMedia("(max-width: 767px)").matches
    );
    const [status, setStatus] = useState<"connecting" | "running" | "exited" | "error">("connecting");
    const [errorMsg, setErrorMsg] = useState("");

    const { theme } = useThemeStore();
    const isDark = darkOnly || theme === "dark" || theme.startsWith("dark-");
    const isDarkRef = useRef(isDark);
    isDarkRef.current = isDark;
    const [darkBg, setDarkBg] = useState(DARK_FALLBACK_BG);

    useEffect(() => {
        const mq = window.matchMedia("(max-width: 767px)");
        const update = () => setIsMobile(mq.matches);
        update();
        if (mq.addEventListener) {
            mq.addEventListener("change", update);
            return () => mq.removeEventListener("change", update);
        }
        mq.addListener(update);
        return () => mq.removeListener(update);
    }, []);

    // 主题切换时热更新已挂载的终端配色（dark/desert 底色不同，须依赖 theme）。
    // App.jsx 更新 body 主题 class 的 effect 在本组件 effect 之后才执行，
    // 同步读会拿到上一个主题的变量值，延后一帧再读
    useEffect(() => {
        const id = requestAnimationFrame(() => {
            const bg = resolveDarkBg();
            setDarkBg(bg);
            const term = termRef.current;
            if (term) {
                term.options.theme = isDark
                    ? { ...DARK_XTERM_BASE, background: bg }
                    : LIGHT_XTERM_THEME;
            }
        });
        return () => cancelAnimationFrame(id);
    }, [isDark, theme]);

    useEffect(() => {
        const term = termRef.current;
        const container = containerRef.current;
        if (!term || !container) return;
        term.options.fontSize = isMobile ? 11 : 13;
        requestAnimationFrame(() => {
            try {
                fitRef.current?.fit();
                wsClient.send({
                    type: "terminal_resize",
                    data: { sessionId, cols: term.cols, rows: term.rows },
                });
            } catch {
                /* fit can throw while the terminal is hidden during mobile transitions */
            }
        });
    }, [isMobile, sessionId]);

    const sendStart = (term: Terminal) => {
        setStatus("connecting");
        setErrorMsg("");
        wsClient.send({
            type: "terminal_start",
            // dark 提示给后端注入 COLORFGBG，支持自动明暗检测的 CLI 会跟随
            data: { sessionId, cols: term.cols, rows: term.rows, dark: isDarkRef.current },
        });
    };

    useEffect(() => {
        const container = containerRef.current;
        if (!container) return;

        const term = new Terminal({
            fontFamily: TERMINAL_FONT_FAMILY,
            fontSize: isMobile ? 11 : 13,
            rescaleOverlappingGlyphs: true,
            cursorBlink: true,
            scrollback: 8000,
            // 渲染层兜底：TUI 给出的前景色与所在格背景对比度不足时，
            // 按亮度自动调整前景色保证可读（不改布局与背景色块）
            minimumContrastRatio: 4.5,
            theme: isDarkRef.current ? darkXtermTheme() : LIGHT_XTERM_THEME,
        });
        const fit = new FitAddon();
        fitRef.current = fit;
        term.loadAddon(fit);
        term.open(container);
        termRef.current = term;

        let disposed = false;
        void document.fonts?.load(`${isMobile ? 11 : 13}px "Eden Terminal"`).then(() => {
            if (disposed || termRef.current !== term) return;
            // Xterm caches its initial cell measurements, so remeasure once the
            // packaged terminal font is available.
            term.options.fontFamily = "monospace";
            term.options.fontFamily = TERMINAL_FONT_FAMILY;
            term.clearTextureAtlas();
            try {
                fit.fit();
                term.refresh(0, Math.max(0, term.rows - 1));
                wsClient.send({
                    type: "terminal_resize",
                    data: { sessionId, cols: term.cols, rows: term.rows },
                });
            } catch {
                /* terminal may be hidden while the font becomes ready */
            }
        });

        const onDataDisposable = term.onData((d) => {
            wsClient.send({ type: "terminal_input", data: { sessionId, data: strToB64(d) } });
        });

        let started = false;
        const ensureStarted = () => {
            if (started || !container) return;
            const rect = container.getBoundingClientRect();
            if (rect.width > 20 && rect.height > 20) {
                started = true;
                try {
                    fit.fit();
                } catch {
                    /* fit error fallback */
                }
                sendStart(term);
            }
        };

        const unsubscribe = wsClient.subscribe((msg: any) => {
            if (!msg?.data || msg.data.sessionId !== sessionId) return;
            switch (msg.type) {
                case "terminal_started":
                    setStatus("running");
                    term.reset();
                    try {
                        fit.fit();
                    } catch {
                        /* fit error fallback */
                    }
                    if (msg.data.buffer) {
                        term.write(b64ToBytes(msg.data.buffer));
                    }
                    // Sync accurate dimensions with server
                    wsClient.send({
                        type: "terminal_resize",
                        data: { sessionId, cols: term.cols, rows: term.rows },
                    });
                    break;
                case "terminal_output":
                    term.write(b64ToBytes(msg.data.data));
                    break;
                case "terminal_exit":
                    setStatus("exited");
                    break;
                case "terminal_error":
                    setStatus("error");
                    setErrorMsg(msg.data.error || "未知错误");
                    break;
            }
        });

        let resizeTimer: ReturnType<typeof setTimeout> | null = null;
        const ro = new ResizeObserver(() => {
            if (!started) {
                ensureStarted();
            }
            if (resizeTimer) clearTimeout(resizeTimer);
            resizeTimer = setTimeout(() => {
                try {
                    fit.fit();
                    wsClient.send({
                        type: "terminal_resize",
                        data: { sessionId, cols: term.cols, rows: term.rows },
                    });
                } catch {
                    /* container may be gone mid-resize */
                }
            }, 60);
        });
        ro.observe(container);

        // Fallback in case ResizeObserver fires after a tick
        const frameId = requestAnimationFrame(() => {
            ensureStarted();
            if (!started) {
                // If container is still unmeasured, force start with safe defaults
                started = true;
                sendStart(term);
            }
        });

        return () => {
            disposed = true;
            // Detach only — the PTY survives so the user can come back.
            cancelAnimationFrame(frameId);
            ro.disconnect();
            if (resizeTimer) clearTimeout(resizeTimer);
            unsubscribe();
            onDataDisposable.dispose();
            term.dispose();
            termRef.current = null;
            fitRef.current = null;
        };
    }, [sessionId]);

    const handleRestart = () => {
        if (termRef.current) sendStart(termRef.current);
    };

    const sendInput = (data: string) => {
        wsClient.send({ type: "terminal_input", data: { sessionId, data: strToB64(data) } });
        termRef.current?.focus();
    };

    return (
        <div
            className={`ahub-pty-terminal flex flex-col h-full overflow-hidden relative ${
                isDark ? "" : "bg-white"
            }`}
            style={isDark ? { background: darkBg } : undefined}
        >
            {(status === "exited" || status === "error") && (
                <div
                    className={`absolute top-0 left-0 right-0 z-10 flex items-center justify-between px-4 py-2 backdrop-blur border-b animate-in fade-in slide-in-from-top-2 duration-200 ${
                        isDark ? "bg-black/40 border-gray-800" : "bg-gray-50/95 border-gray-200"
                    }`}
                >
                    <span className={`text-xs ${status === "error" ? (isDark ? "text-red-400" : "text-red-600") : (isDark ? "text-gray-400" : "text-gray-500")}`}>
                        {status === "error" ? errorMsg : "进程已退出"}
                    </span>
                    <button
                        onClick={handleRestart}
                        className={`flex items-center gap-1 px-2 py-1 rounded-md text-[11px] transition-colors ${
                            isDark ? "text-gray-300 hover:bg-gray-700/60" : "text-gray-600 hover:bg-gray-200/80"
                        }`}
                        title="重新启动终端进程"
                    >
                        <RotateCcw size={12} /> 重启
                    </button>
                </div>
            )}
            <div ref={containerRef} className="flex-1 w-full min-h-0 px-1 py-1 md:px-2 overflow-hidden" />
            <div
                className={`md:hidden flex items-center gap-1 px-2 py-1.5 border-t safe-bottom ${
                    isDark ? "border-white/10 bg-black/20" : "border-gray-200 bg-gray-50"
                }`}
            >
                {[
                    ["Esc", "\x1b"],
                    ["Tab", "\t"],
                    ["^C", "\x03"],
                    ["/", "/"],
                    ["Enter", "\r"],
                ].map(([label, data]) => (
                    <button
                        key={label}
                        type="button"
                        onClick={() => sendInput(data)}
                        className={`h-8 flex-1 rounded-md text-[11px] font-semibold transition-colors active:scale-95 ${
                            isDark
                                ? "bg-white/10 text-gray-200 hover:bg-white/20"
                                : "bg-white text-gray-700 border border-gray-200 hover:bg-gray-100"
                        }`}
                    >
                        {label}
                    </button>
                ))}
            </div>
        </div>
    );
}
