import { Suspense, useState, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { Search, ChevronRight, ChevronDown, FolderOpen, Folder, FileText, FileCode, FileJson, Image as ImageIcon, FileArchive, Settings, Loader2, FolderInput, PanelLeftOpen, PanelRightOpen, PanelRightClose, Code2, Eye, History, X, Star, Copy, Quote, Trash2, PanelsTopLeft, Plus as PlusIcon, PackageOpen, RefreshCw, StickyNote, ClipboardList, Brain, Workflow, Zap, Globe, Cloud, Laptop, FilePlus, FolderPlus, Edit3, AlertTriangle, Check, Save, Film, Music, Download, ExternalLink } from "lucide-react";
import { useEdenStore } from "~/store/useEdenStore";
import { useAuthStore } from "@/store/authStore";
import { useUiSettingsStore, type OpenFileTab, isSameWorkspaceTab } from "~/store/uiSettingsStore";
import { useExtensionStore } from "~/store/extensionStore";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { MobileBackButton } from "@/components/common/MobileBackButton";
import { Switch } from "@/components/ui/switch";
import { motion, AnimatePresence } from "framer-motion";
import { wsClient } from "~/utils/WebSocketClient";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useThemeStore, isDarkTheme } from "~/store/themeStore";
import { DockedPanel } from "@/components/common/DockedPanel";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import {
    CHAT_BACKGROUND_PRESETS,
    clearChatBackground,
    fileToDataUrl,
    getChatBackgroundUrl,
    storeChatBackgroundUrl,
} from "~/utils/chatBackgrounds";
import { SyntaxHighlighter } from "~/components/common/SyntaxHighlighter";
import { MODAL_LAYER_CLASS, ModalPortal } from "@/components/ui/ModalPortal";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import { getSessionProjectPath, groupSessionsByProject } from "@/components/common/SessionRecordPicker";
import { parseFileReference } from "~/utils/fileReferences";
import { getRoomScopeKey, resolveRoomExtensionMap } from "~/utils/roomExtensionScope";
import { miniProgramIconSrc } from "~/utils/miniProgramIcons";
import { MiniProgramWorkspace } from "../features/MiniProgramWorkspace";
import {
    getPreferredSessionDetailsDisplayMode,
    setPreferredSessionDetailsDisplayMode,
    type FileSelectionPayload,
    type SessionDetailsDisplayMode,
} from "./sessionDetailsPreferences";
import { PiPluginWorkspace } from "./PiPluginWorkspace";
import { harnessProfilesAPI } from "~/services/api/harnessProfiles";
import { HARNESS_CONVERSATION_SURFACE_PLUGIN_ID } from "./HarnessConversationSurface";
import { groupsAPI } from "~/services/api";
import { getDefaultUserAvatar } from "@/constants/userAvatar";
import { resolveAgentOwnership } from "~/utils/agentOwnership";
import { SessionHistoryDialog } from "./session-details/SessionHistoryDialog";
import { SessionChatDialogs } from "./session-details/SessionChatDialogs";
import { SessionAddMemberModal } from "./session-details/SessionAddMemberModal";
import { SessionFsDialogs } from "./session-details/SessionFsDialogs";

export {
    getPreferredSessionDetailsDisplayMode,
    setPreferredSessionDetailsDisplayMode,
    type FileSelectionPayload,
    type SessionDetailsDisplayMode,
} from "./sessionDetailsPreferences";

export interface SessionDetailsProps {
    sessionId: string;
    onClose: () => void;
    isOpen: boolean;
    /** When set (with a changing nonce), opens this file directly in the file viewer. */
    requestFilePath?: string;
    requestFileRoot?: string;
    requestNonce?: number;
    requestType?: "file" | "miniProgram";
    requestAppId?: string;
    requestTitle?: string;
    /** When changed, discard any file/tree view and return to chat details. */
    resetToMainNonce?: number;
    /** 会话是否有唯一且支持终端模式的 CLI agent（后端能力上报） */
    supportsTerminal?: boolean;
    terminalMode?: boolean;
    onToggleTerminalMode?: (val: boolean) => void;
    /** Width from the viewport's left edge to the chat content; used to cover the chat list exactly. */
    leftDockWidth?: number;
    /** Render as an in-flow workspace pane instead of a fixed overlay/drawer. */
    embedded?: boolean;
    /** Request moving this panel into the left workspace split. */
    onDockToSplit?: (request?: { path: string; root?: string }) => void;
    /** Request moving this panel back to the default right drawer. */
    onDockToDrawer?: (request?: { path: string; root?: string }, mode?: SessionDetailsDisplayMode) => void;
    /** Request a one-shot layout mode from the parent when moving between split/drawer. */
    displayModeRequest?: { mode: SessionDetailsDisplayMode; nonce: number };
    /** Actions for text selected inside a file preview. */
    onFavoriteFileSelection?: (selection: FileSelectionPayload) => void;
    onQuoteFileSelection?: (selection: FileSelectionPayload) => void;
    /** Notifies parent when the viewed file path changes */
    onActiveFileChange?: (file: { path: string; root?: string; type?: "file" | "miniProgram"; appId?: string; title?: string } | null) => void;
}

export function SessionDetails({
    sessionId,
    onClose,
    isOpen,
    requestFilePath,
    requestFileRoot,
    requestNonce,
    requestType,
    requestAppId,
    requestTitle,
    resetToMainNonce,
    supportsTerminal,
    terminalMode,
    onToggleTerminalMode,
    leftDockWidth,
    embedded = false,
    onDockToSplit,
    onDockToDrawer,
    displayModeRequest,
    onFavoriteFileSelection,
    onQuoteFileSelection,
    onActiveFileChange,
}: SessionDetailsProps) {
    const sessions = useEdenStore((state) => state.sessions);
    const updateSession = useEdenStore((state) => state.updateSession);
    const agents = useEdenStore((state) => state.agents);
    const miniPrograms = useEdenStore((state) => state.miniPrograms);
    const messages = useEdenStore((state) => state.messages);
    const loadMessagesFromDB = useEdenStore((state) => state.loadMessagesFromDB);
    const setActiveSessionId = useEdenStore((state) => state.setActiveSessionId);
    const deleteSession = useEdenStore((state) => state.deleteSession);
    const directChatSessionDisplayByAgent = useUiSettingsStore((state) => state.directChatSessionDisplayByAgent);
    const setDirectChatSessionDisplayForAgent = useUiSettingsStore((state) => state.setDirectChatSessionDisplayForAgent);
    const sessionFileSplit = useUiSettingsStore((state) => state.sessionFileSplit[sessionId]);
    const sessionFileTabs = sessionFileSplit?.tabs || [];
    const setSessionFileSplit = useUiSettingsStore((state) => state.setSessionFileSplit);
    const { theme } = useThemeStore();
    const [isDesktopViewport, setIsDesktopViewport] = useState(
        () => typeof window === "undefined" || window.matchMedia("(min-width: 768px)").matches
    );
    const session = sessions.find((s) => s.id === sessionId);

    if (!session) return null;
    const directChatSessionDisplay =
        session.type === "direct"
            ? directChatSessionDisplayByAgent[session.agentId] || "quick"
            : "quick";

    const [showAnnouncementDialog, setShowAnnouncementDialog] = useState(false);
    const [announcementText, setAnnouncementText] = useState("");
    const [showGroupNameDialog, setShowGroupNameDialog] = useState(false);
    const [groupName, setGroupName] = useState("");
    const [showHistoryDialog, setShowHistoryDialog] = useState(false);
    const [historyQuery, setHistoryQuery] = useState("");
    const [historyProjectFilter, setHistoryProjectFilter] = useState("all");
    const [historyDeleteId, setHistoryDeleteId] = useState<string | null>(null);
    const [historyDeletingId, setHistoryDeletingId] = useState<string | null>(null);
    const [memberQuery, setMemberQuery] = useState("");
    const [showSessionSwitchOptions, setShowSessionSwitchOptions] = useState(false);
    const [showPiPluginWorkspace, setShowPiPluginWorkspace] = useState(false);
    const [showExtensionsOptions, setShowExtensionsOptions] = useState(false);

    // 会话级插件配置
    const extensions = useExtensionStore((state) => state.extensions);
    const sessionExtensionVisibility = useExtensionStore((state) => state.sessionExtensionVisibility);
    const toggleSessionExtension = useExtensionStore((state) => state.toggleSessionExtension);
    const setSessionExtensionVisible = useExtensionStore((state) => state.setSessionExtensionVisible);
    const activeExtensionId = useExtensionStore((state) => state.activeExtensionId);
    const closeSidecar = useExtensionStore((state) => state.closeSidecar);

    const roomScopeKey = getRoomScopeKey(session, sessionId);
    const sessionExtensionMap = resolveRoomExtensionMap(sessionExtensionVisibility, session, sessionId);
    const enabledExtensionsCount = extensions.filter((ext) => ext.enabled && !!sessionExtensionMap[ext.id]).length;

    // 运行模式（云端模式 vs 本地沙盒）状态检测
    const sessionMetadata = ((session.metadata || {}) as Record<string, any>);
    const sessionMemberIds: string[] =
        session.memberIds ||
        sessionMetadata.agent_ids ||
        sessionMetadata.agentIds ||
        [];
    const directAgentId =
        session.type === "direct"
            ? session.agentId
            : sessionMemberIds.length === 1
            ? sessionMemberIds[0]
            : null;
    const directAgent = directAgentId
        ? agents.find((a) => {
            if (!a) return false;
            if (a.id === directAgentId || (a as any).displayId === directAgentId) return true;
            const normA = a.id.replace(/@.*$/, "").toLowerCase();
            const normTarget = directAgentId.replace(/@.*$/, "").toLowerCase();
            return normA === normTarget || a.name?.toLowerCase() === normTarget;
        })
        : null;
    const effectiveSupportsTerminal =
        supportsTerminal ||
        !!(directAgent?.metadata as any)?.supportsTerminal ||
        !!(directAgent as any)?.supportsTerminal ||
        Boolean(
            directAgent?.id?.includes("qwen-code") ||
            directAgent?.name?.includes("qwen-code") ||
            (typeof directAgentId === "string" && directAgentId.includes("qwen-code"))
        );
    const supportsCloudMode =
        !!(directAgent?.metadata as any)?.supportsCloudMode ||
        directAgent?.type === "eden" ||
        directAgent?.id?.toLowerCase().startsWith("eden@");

    // 运行模式（云端模式 vs 本地沙盒）状态检测：支持乐观即时响应与多字段自适应
    const [localModeOverride, setLocalModeOverride] = useState<string | null>(null);
    useEffect(() => {
        setLocalModeOverride(null);
    }, [sessionId]);

    const isCloudMode =
        localModeOverride !== null
            ? localModeOverride === "cloud"
            : (session as any)?.executionMode === "cloud" ||
              sessionMetadata?.execution_mode === "cloud" ||
              sessionMetadata?.executionMode === "cloud";

    const handleToggleCloudMode = (enabled: boolean) => {
        const targetMode = enabled ? "cloud" : "local";
        if (targetMode === "cloud" && terminalMode) {
            onToggleTerminalMode?.(false);
        }
        const defaultCloudDir = `~/.eden/cloud-sandboxes/Eden的云端工作空间/${sessionId}`;

        // 1. 本地组件状态即刻更新（0ms 交互响应，高亮即时翻转）
        setLocalModeOverride(targetMode);

        // 2. Zustand Store 乐观更新，驱动 ChatList、ChatWindow 等全局联动刷新
        updateSession(sessionId, {
            executionMode: targetMode,
            metadata: {
                ...sessionMetadata,
                executionMode: targetMode,
                execution_mode: targetMode,
                ...(enabled && !sessionMetadata.cloudWorkspaceDir ? {
                    cloudWorkspaceDir: defaultCloudDir,
                    cloud_workspace_dir: defaultCloudDir,
                } : {}),
            },
        });

        // 3. 向后端 WebSocket 发送持久化更新
        wsClient.send({
            type: "update_session",
            data: {
                sessionId,
                updates: {
                    executionMode: targetMode,
                    execution_mode: targetMode,
                    ...(enabled && !sessionMetadata.cloudWorkspaceDir ? {
                        cloudWorkspaceDir: defaultCloudDir,
                        cloud_workspace_dir: defaultCloudDir,
                    } : {}),
                },
            },
        });
        setFsToast({
            message: enabled ? "已切换至云端模式（独立沙盒工作区）" : "已切换至本地模式",
            type: "success",
        });
    };

    // 当前聊天室的背景图片设置
    const [showBackgroundDialog, setShowBackgroundDialog] = useState(false);
    const currentBackgroundUrl = getChatBackgroundUrl(sessionId, session.metadata);
    const chatBgFileInputRef = useRef<HTMLInputElement>(null);

    const applyChatBackground = (url: string, isCustom = false) => {
        storeChatBackgroundUrl(sessionId, url, isCustom);
        if (!isCustom) {
            wsClient.send({
                type: "update_session",
                data: {
                    sessionId,
                    updates: { chatBackground: url },
                },
            });
        }
        setShowBackgroundDialog(false);
    };

    const handleSelectPresetBackground = (url: string) => {
        applyChatBackground(url, false);
    };

    const handleChatBgFileChange = async (event: React.ChangeEvent<HTMLInputElement>) => {
        const file = event.target.files?.[0];
        if (!file) return;
        try {
            const dataUrl = await fileToDataUrl(file);
            wsClient.send({
                type: "update_session",
                data: {
                    sessionId,
                    updates: { chatBackground: "" },
                },
            });
            storeChatBackgroundUrl(sessionId, dataUrl, true);
            setShowBackgroundDialog(false);
        } catch {
            // ignore
        }
        event.target.value = "";
    };

    const handleClearChatBackground = () => {
        clearChatBackground(sessionId);
        wsClient.send({
            type: "update_session",
            data: {
                sessionId,
                updates: { chatBackground: "" },
            },
        });
        setShowBackgroundDialog(false);
    };

    useEffect(() => {
        const media = window.matchMedia("(min-width: 768px)");
        const syncViewport = () => setIsDesktopViewport(media.matches);
        syncViewport();
        media.addEventListener?.("change", syncViewport);
        return () => media.removeEventListener?.("change", syncViewport);
    }, []);

    // Display mode: right dock is modal-like; left dock intentionally has no backdrop
    // so the chat can keep receiving input while files stay visible over the chat list.
    const [displayMode, setDisplayMode] = useState<SessionDetailsDisplayMode>(getPreferredSessionDetailsDisplayMode);
    const isLeftDock = displayMode === "leftDock";

    // Add-member picker: opens a modal to invite agents not yet in this session.
    const [showAddMember, setShowAddMember] = useState(false);
    const [pendingMemberIds, setPendingMemberIds] = useState<Set<string>>(new Set());
    const [addMemberQuery, setAddMemberQuery] = useState("");

    // File browser view state: drill into the working directory
    type FsEntry = { name: string; is_dir: boolean; size: number };
    type FileData = {
        content?: string;
        is_binary?: boolean;
        size?: number;
        truncated?: boolean;
        error?: string;
        is_dir?: boolean;
        path?: string;
        matches?: string[];
        requested_path?: string;
        expanded_path?: string;
        attempted_path?: string;
        searched_path?: string;
    };
    const [view, setView] = useState<"main" | "tree" | "file" | "miniProgram">("main");
    const isWorkspaceView = view !== "main";
    const panelIsLeftDock = isWorkspaceView && isLeftDock;
    const [activeAppId, setActiveAppId] = useState<string | null>(null);
    const [miniProgramRefreshNonce, setMiniProgramRefreshNonce] = useState(0);
    const [treePath, setTreePath] = useState("");
    const [treeRoot, setTreeRoot] = useState("");
    const [entries, setEntries] = useState<FsEntry[]>([]);
    const [loadingTree, setLoadingTree] = useState(false);
    const [expandedDirectories, setExpandedDirectories] = useState<Set<string>>(() => new Set());
    const [nestedEntries, setNestedEntries] = useState<Record<string, FsEntry[]>>({});
    const [loadingDirectories, setLoadingDirectories] = useState<Set<string>>(() => new Set());
    // 文件列表右键菜单与操作状态
    const [treeContextMenu, setTreeContextMenu] = useState<{
        visible: boolean;
        x: number;
        y: number;
        target: {
            type: "item" | "blank";
            entry?: FsEntry;
            entryPath?: string;
            parentPath: string;
        };
    } | null>(null);
    const menuOpenedAtRef = useRef<number>(0);
    const treeContextMenuRef = useRef<HTMLDivElement>(null);

    // 监听全局 pointerdown，在菜单外部点击时关闭菜单；加入 150ms 保护期，避免 Mac 触控板双指轻点抬起时误触发关闭
    useEffect(() => {
        if (!treeContextMenu?.visible) return;

        const handlePointerDown = (e: MouseEvent | PointerEvent) => {
            if (Date.now() - menuOpenedAtRef.current < 150) return;
            if (treeContextMenuRef.current && !treeContextMenuRef.current.contains(e.target as Node)) {
                setTreeContextMenu(null);
            }
        };

        const handleKeyDown = (e: KeyboardEvent) => {
            if (e.key === "Escape") {
                setTreeContextMenu(null);
            }
        };

        const handleScroll = () => {
            setTreeContextMenu(null);
        };

        window.addEventListener("pointerdown", handlePointerDown, true);
        window.addEventListener("keydown", handleKeyDown);
        window.addEventListener("scroll", handleScroll, true);
        return () => {
            window.removeEventListener("pointerdown", handlePointerDown, true);
            window.removeEventListener("keydown", handleKeyDown);
            window.removeEventListener("scroll", handleScroll, true);
        };
    }, [treeContextMenu?.visible]);

    const [fsToast, setFsToast] = useState<{ message: string; type?: "info" | "success" | "error" } | null>(null);
    const [fsCreateDialog, setFsCreateDialog] = useState<{
        open: boolean;
        type: "file" | "dir";
        parentDir: string;
        name: string;
        error?: string;
        submitting?: boolean;
    }>({
        open: false,
        type: "file",
        parentDir: "",
        name: "",
    });
    const [fsRenameDialog, setFsRenameDialog] = useState<{
        open: boolean;
        targetPath: string;
        parentDir: string;
        oldName: string;
        newName: string;
        isDir: boolean;
        error?: string;
        submitting?: boolean;
    }>({
        open: false,
        targetPath: "",
        parentDir: "",
        oldName: "",
        newName: "",
        isDir: false,
    });
    const [fsDeleteDialog, setFsDeleteDialog] = useState<{
        open: boolean;
        targetPath: string;
        parentDir: string;
        name: string;
        isDir: boolean;
        submitting?: boolean;
    }>({
        open: false,
        targetPath: "",
        parentDir: "",
        name: "",
        isDir: false,
    });
    const [filePath, setFilePath] = useState("");
    const [fileRoot, setFileRoot] = useState("");
    const [fileData, setFileData] = useState<FileData | null>(null);
    const [fileOpenedFromTree, setFileOpenedFromTree] = useState(false);
    const [loadingFile, setLoadingFile] = useState(false);
    const [showSource, setShowSource] = useState(false);
    const filePreviewRef = useRef<HTMLDivElement>(null);
    const [selectionMenu, setSelectionMenu] = useState<{
        x: number;
        y: number;
        text: string;
        path: string;
    } | null>(null);

    const [editContent, setEditContent] = useState<string>("");
    const [saveStatus, setSaveStatus] = useState<"saved" | "saving" | "unsaved">("saved");
    const autoSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
    const lastSavedContentRef = useRef<string>("");
    const currentFilePathRef = useRef<string>("");
    const textareaRef = useRef<HTMLTextAreaElement>(null);
    const lineNumbersRef = useRef<HTMLDivElement>(null);

    // 仅在切换文件或首次载入时初始化，保存成功时绝不可重新全量赋给 textarea，以保护浏览器原生 Command+Z 撤销历史
    useEffect(() => {
        if (fileData && !fileData.error && !fileData.is_binary) {
            if (currentFilePathRef.current !== filePath) {
                currentFilePathRef.current = filePath;
                const initialContent = fileData.content || "";
                setEditContent(initialContent);
                lastSavedContentRef.current = initialContent;
                setSaveStatus("saved");
            }
        }
    }, [filePath, fileData]);

    const isFileDirty = Boolean(
        fileData &&
        !fileData.is_binary &&
        !fileData.error &&
        editContent !== lastSavedContentRef.current
    );

    const triggerAutoSave = async (contentToSave: string) => {
        if (!filePath || fileData?.truncated || fileData?.is_binary) return;
        if (contentToSave === lastSavedContentRef.current) {
            setSaveStatus("saved");
            return;
        }
        setSaveStatus("saving");
        try {
            const res = await fetch("/api/fs/write", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    path: filePath,
                    content: contentToSave,
                    root: fileRoot,
                }),
            });
            const data = await res.json();
            if (res.ok && data.success) {
                lastSavedContentRef.current = contentToSave;
                setSaveStatus("saved");
                // 仅同步内存引用与元信息，绝不重新调用 setEditContent 破坏撤销栈
                setFileData((prev) => (prev ? { ...prev, content: contentToSave, size: data.size ?? prev.size } : prev));
            } else {
                setSaveStatus("unsaved");
                const errMsg = data.error || (typeof data.detail === "string" ? data.detail : "自动保存失败");
                setFsToast({ message: errMsg, type: "error" });
            }
        } catch (err: any) {
            console.error("[AutoSave error]:", err);
            setSaveStatus("unsaved");
            setFsToast({ message: err.message || "网络请求失败，未能保存", type: "error" });
        }
    };

    const handleContentChange = (newVal: string) => {
        setEditContent(newVal);
        if (newVal !== lastSavedContentRef.current) {
            setSaveStatus("unsaved");
            if (autoSaveTimerRef.current) {
                clearTimeout(autoSaveTimerRef.current);
            }
            autoSaveTimerRef.current = setTimeout(() => {
                triggerAutoSave(newVal);
            }, 800);
        } else {
            setSaveStatus("saved");
            if (autoSaveTimerRef.current) {
                clearTimeout(autoSaveTimerRef.current);
            }
        }
    };

    const handleEditorBlur = () => {
        if (editContent !== lastSavedContentRef.current) {
            if (autoSaveTimerRef.current) clearTimeout(autoSaveTimerRef.current);
            triggerAutoSave(editContent);
        }
    };

    const handleEditorKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
        if ((e.metaKey || e.ctrlKey) && (e.key === "s" || e.key === "S")) {
            e.preventDefault();
            if (autoSaveTimerRef.current) clearTimeout(autoSaveTimerRef.current);
            triggerAutoSave(editContent);
            return;
        }
        if (e.key === "Tab") {
            e.preventDefault();
            // document.execCommand 插入文本会被浏览器记入原生撤销栈，支持 Command+Z 撤销
            const ok = typeof document !== "undefined" && document.execCommand?.("insertText", false, "  ");
            if (!ok) {
                const target = e.currentTarget;
                const start = target.selectionStart;
                const end = target.selectionEnd;
                target.setRangeText("  ", start, end, "end");
                handleContentChange(target.value);
            }
        }
    };

    const handleEditorScroll = (e: React.UIEvent<HTMLTextAreaElement>) => {
        if (lineNumbersRef.current) {
            lineNumbersRef.current.scrollTop = e.currentTarget.scrollTop;
        }
    };

    const editorLineCount = (editContent || "").split("\n").length;

    useEffect(() => {
        const onGlobalKeyDown = (e: KeyboardEvent) => {
            if ((e.metaKey || e.ctrlKey) && (e.key === "s" || e.key === "S")) {
                if (view === "file" && isFileDirty) {
                    e.preventDefault();
                    if (autoSaveTimerRef.current) clearTimeout(autoSaveTimerRef.current);
                    triggerAutoSave(editContent);
                }
            }
        };
        window.addEventListener("keydown", onGlobalKeyDown);
        return () => window.removeEventListener("keydown", onGlobalKeyDown);
    }, [view, isFileDirty, filePath, editContent, fileRoot]);

    const fileExt = (filePath || "").split(".").pop()?.toLowerCase() || "";
    const isMd = fileExt === "md" || fileExt === "markdown";
    const isHtml = fileExt === "html" || fileExt === "htm";
    const isPdf = fileExt === "pdf";
    const isImage = ["png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "bmp"].includes(fileExt);
    const isVideo = ["mp4", "webm", "ogg", "mov", "m4v", "mkv", "avi"].includes(fileExt);
    const isAudio = ["mp3", "wav", "m4a", "aac", "flac"].includes(fileExt);
    // URL that streams the file's raw bytes so the browser can render PDF/images/video/audio inline.
    const rawUrl = `/api/fs/raw?path=${encodeURIComponent(filePath)}&root=${encodeURIComponent(fileRoot)}`;
    const langForExt = (ext: string): string => {
        const normalized = (ext || "").toLowerCase().replace(/^\./, "");
        const map: Record<string, string> = {
            ts: "typescript", tsx: "tsx", js: "javascript", jsx: "jsx", mjs: "javascript", cjs: "javascript",
            py: "python", rb: "ruby", go: "go", rs: "rust", java: "java", kt: "kotlin", swift: "swift",
            c: "c", h: "c", cpp: "cpp", cc: "cpp", hpp: "cpp", cs: "csharp", php: "php",
            sh: "bash", bash: "bash", zsh: "bash", fish: "bash",
            json: "json", yaml: "yaml", yml: "yaml", toml: "toml", ini: "ini", xml: "xml",
            css: "css", scss: "scss", less: "less", sql: "sql", graphql: "graphql",
            dockerfile: "docker", makefile: "makefile", lua: "lua", r: "r", dart: "dart", vue: "markup",
            md: "markdown", markdown: "markdown", html: "markup", htm: "markup",
        };
        return map[normalized] || "text";
    };

    const currentAnnouncement = session.metadata?.description || "";
    const currentWorkingDir = session.metadata?.working_dir ?? session.metadata?.workingDir ?? "";
    const cloudWorkspaceDir =
        sessionMetadata.cloud_workspace_dir ||
        sessionMetadata.cloudWorkspaceDir ||
        `~/.eden/cloud-sandboxes/Eden的云端工作空间/${sessionId}`;
    const resolveWorkingDir = isCloudMode ? cloudWorkspaceDir : currentWorkingDir;
    const isDeepSeekHarnessSession =
        session.type === "direct" && session.agentId === "deepseek-harness@local";
    const isPiCodingSession =
        session.type === "direct" && (
            session.agentId === "pi_coding_agent" ||
            agents.find((agent) => agent.id === session.agentId)?.type === "pi_coding_agent"
        );
    const [webUiToggling, setWebUiToggling] = useState(false);
    const isHarnessWebUiEnabled =
        isDeepSeekHarnessSession &&
        session.metadata?.deepseekHarness?.surfacePluginId === HARNESS_CONVERSATION_SURFACE_PLUGIN_ID;

    const handleToggleHarnessWebUi = async (enabled: boolean) => {
        if (!isDeepSeekHarnessSession || webUiToggling) return;
        if (enabled) {
            setWebUiToggling(true);
            try {
                const res = await harnessProfilesAPI.startWebUi();
                if (!res.ok) {
                    alert(`启动 Web UI 失败: ${res.error || "未知原因"}`);
                    return;
                }
                wsClient.send({
                    type: "update_session",
                    data: {
                        sessionId,
                        updates: {
                            deepseekHarness: {
                                surfacePluginId: HARNESS_CONVERSATION_SURFACE_PLUGIN_ID,
                            },
                        },
                    },
                });
            } catch (err: any) {
                alert(`启动 Web UI 服务异常: ${err?.message || err}`);
            } finally {
                setWebUiToggling(false);
            }
        } else {
            setWebUiToggling(true);
            try {
                wsClient.send({
                    type: "update_session",
                    data: {
                        sessionId,
                        updates: {
                            deepseekHarness: {
                                surfacePluginId: null,
                            },
                        },
                    },
                });
            } finally {
                setWebUiToggling(false);
            }
        }
    };
    const normalizeHistoryTitle = (value: string) =>
        value
            .replace(/\s+/g, " ")
            .replace(/^[#>*`"'“”‘’\-\s]+|[#>*`"'“”‘’\-\s]+$/g, "")
            .trim();
    const historyTitleFor = (historySession: typeof session) => {
        const historyMessages = messages.get(historySession.id) || [];
        const firstUserMessage = historyMessages.find((message: any) => message.isUser || message.sender === "user");
        const fallbackMessage = historyMessages[historyMessages.length - 1];
        const rawTitle =
            firstUserMessage?.content?.trim() ||
            fallbackMessage?.content?.trim() ||
            historySession.lastMessage?.content?.trim() ||
            "";
        const cleaned = normalizeHistoryTitle(rawTitle);
        if (!cleaned) return historySession.name;
        const sentence = cleaned.split(/[。！？!?。\n\r]/).find(Boolean)?.trim();
        return (sentence || cleaned).slice(0, 40);
    };
    const historyDateFor = (timestamp: number) =>
        new Date(timestamp).toLocaleDateString("zh-CN", {
            month: "long",
            day: "numeric",
        });
    const historicalSessions = sessions
        .filter((s) => {
            if (s.id === sessionId) return false;
            const currentParticipants =
                session.type === "group"
                    ? [...((session as any).memberIds || [])].sort().join(",")
                    : (session.type === "direct_friend"
                        ? (session.id || "")
                        : (session as any).agentId || "");
            const sParticipants =
                s.type === "group"
                    ? [...((s as any).memberIds || [])].sort().join(",")
                    : (s.type === "direct_friend"
                        ? (s.id || "")
                        : (s as any).agentId || "");
            return Boolean(currentParticipants && sParticipants === currentParticipants);
        })
        .sort((a, b) => b.updatedAt - a.updatedAt);
    const historicalSessionIds = historicalSessions.map((s) => s.id).join("|");
    const trimmedHistoryQuery = historyQuery.trim();
    const historyProjectFilters = (() => {
        const counts = new Map<string, number>();
        historicalSessions.forEach((historySession) => {
            const path = getSessionProjectPath(historySession);
            const id = path || "__unassigned_project__";
            counts.set(id, (counts.get(id) || 0) + 1);
        });
        const filters = Array.from(counts.entries())
            .map(([id, count]) => ({
                id,
                count,
                label: id === "__unassigned_project__"
                    ? "未归档项目"
                    : (id ? String(id).split(/[\\/]/).filter(Boolean).slice(-1)[0] : "") || id || "项目",
                path: id === "__unassigned_project__" ? "" : id,
            }))
            .sort((a, b) => {
                if (a.id === "__unassigned_project__") return 1;
                if (b.id === "__unassigned_project__") return -1;
                return b.count - a.count || a.label.localeCompare(b.label, "zh-CN");
            });
        return [{ id: "all", label: "全部项目", count: historicalSessions.length, path: "" }, ...filters];
    })();
    const projectFilteredHistoricalSessions = historyProjectFilter === "all"
        ? historicalSessions
        : historicalSessions.filter((historySession) => {
            const path = getSessionProjectPath(historySession);
            return (path || "__unassigned_project__") === historyProjectFilter;
        });
    const filteredHistoricalSessions = trimmedHistoryQuery
        ? projectFilteredHistoricalSessions.filter((s) =>
            fuzzyMatchFields(
                [
                    historyTitleFor(s),
                    s.name,
                    historyDateFor(s.updatedAt),
                    s.lastMessage?.content || "",
                    getSessionProjectPath(s),
                ],
                trimmedHistoryQuery
            )
        )
        : projectFilteredHistoricalSessions;
    const filteredHistoryProjectGroups = groupSessionsByProject(filteredHistoricalSessions);

    const handleHistoryDelete = async (historySession: typeof session) => {
        setHistoryDeletingId(historySession.id);
        try {
            await deleteSession(historySession.id);
            setHistoryDeleteId(null);
        } finally {
            setHistoryDeletingId(null);
        }
    };

    useEffect(() => {
        if (!showHistoryDialog) return;
        const missingHistorySessions = historicalSessions.filter((s) => !(messages.get(s.id) || []).length);
        if (!missingHistorySessions.length) return;
        let cancelled = false;
        (async () => {
            for (const historySession of missingHistorySessions) {
                if (cancelled) return;
                await loadMessagesFromDB(historySession.id);
            }
        })();
        return () => {
            cancelled = true;
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [showHistoryDialog, historicalSessionIds, loadMessagesFromDB]);

    useEffect(() => {
        setAnnouncementText(currentAnnouncement);
    }, [sessionId, currentAnnouncement]);

    // Reset to the main view whenever the panel re-opens or switches session
    useEffect(() => {
        if (requestFilePath || requestAppId) return;
        setView("main");
        setShowAnnouncementDialog(false);
        setShowGroupNameDialog(false);
        setGroupName("");
        setShowHistoryDialog(false);
        setHistoryQuery("");
        setHistoryProjectFilter("all");
        setHistoryDeleteId(null);
        setSelectionMenu(null);
    }, [sessionId, isOpen, requestFilePath, requestAppId]);

    useEffect(() => {
        if (!resetToMainNonce) return;
        setView("main");
        setShowHistoryDialog(false);
        setHistoryQuery("");
        setSelectionMenu(null);
    }, [resetToMainNonce]);

    useEffect(() => {
        if (!displayModeRequest) return;
        setDisplayMode(displayModeRequest.mode);
        setPreferredSessionDetailsDisplayMode(displayModeRequest.mode);
    }, [displayModeRequest?.nonce]);

    useEffect(() => {
        if (!selectionMenu) return;
        const close = () => setSelectionMenu(null);
        const closeOnEscape = (event: KeyboardEvent) => {
            if (event.key === "Escape") close();
        };
        window.addEventListener("resize", close);
        document.addEventListener("scroll", close, true);
        document.addEventListener("keydown", closeOnEscape);
        return () => {
            window.removeEventListener("resize", close);
            document.removeEventListener("scroll", close, true);
            document.removeEventListener("keydown", closeOnEscape);
        };
    }, [selectionMenu]);

    const handleFileSelectionMenu = (event: React.MouseEvent<HTMLDivElement>) => {
        const selection = window.getSelection();
        const text = selection?.toString().trim() || "";
        const preview = filePreviewRef.current;
        if (!text || !selection?.rangeCount || !preview) {
            setSelectionMenu(null);
            return;
        }
        const range = selection.getRangeAt(0);
        const ancestor = range.commonAncestorContainer;
        const selectedNode = ancestor.nodeType === Node.TEXT_NODE ? ancestor.parentNode : ancestor;
        if (!selectedNode || !preview.contains(selectedNode)) {
            setSelectionMenu(null);
            return;
        }

        event.preventDefault();
        const menuWidth = 176;
        const menuHeight = 126;
        setSelectionMenu({
            x: Math.max(8, Math.min(event.clientX, window.innerWidth - menuWidth - 8)),
            y: Math.max(8, Math.min(event.clientY, window.innerHeight - menuHeight - 8)),
            text,
            path: filePath,
        });
    };

    const copyFileSelection = async () => {
        if (!selectionMenu) return;
        try {
            await navigator.clipboard.writeText(selectionMenu.text);
        } catch (error) {
            console.error("Failed to copy file selection", error);
        }
        setSelectionMenu(null);
    };

    const basename = (p: string) => (p || "").replace(/[/\\]+$/, "").split(/[/\\]/).pop() || p || "";
    const parentDir = (p: string) => (p || "").replace(/[/\\]+$/, "").split(/[/\\]/).slice(0, -1).join("/") || "/";

    const getTabKey = (t: { type?: "file" | "miniProgram"; path: string; appId?: string }) =>
        t.type === "miniProgram" ? `mp:${t.appId || t.path.replace(/^mp:/, "")}` : t.path;

    const effectiveTabs: OpenFileTab[] = (() => {
        let rawTabs = [...sessionFileTabs];
        const tabs: OpenFileTab[] = [];
        for (const t of rawTabs) {
            const idx = tabs.findIndex((u) => isSameWorkspaceTab(u, t));
            if (idx === -1) {
                tabs.push(t);
            } else if ((t.path || "").length > (tabs[idx].path || "").length) {
                tabs[idx] = t;
            }
        }

        if (view === "miniProgram" && activeAppId) {
            const currentItem = {
                type: "miniProgram" as const,
                path: `mp:${activeAppId}`,
                appId: activeAppId,
            };
            if (!tabs.some((t) => isSameWorkspaceTab(t, currentItem))) {
                const app = miniPrograms.find((p) => p.id === activeAppId);
                tabs.push({
                    type: "miniProgram",
                    path: `mp:${activeAppId}`,
                    appId: activeAppId,
                    title: app?.name || activeAppId,
                });
            }
        } else if (view === "file" && filePath) {
            const currentItem = {
                type: "file" as const,
                path: filePath,
            };
            const existingIdx = tabs.findIndex((t) => isSameWorkspaceTab(t, currentItem));
            if (existingIdx === -1) {
                tabs.push({
                    type: "file",
                    path: filePath,
                    root: fileRoot,
                    title: basename(filePath),
                });
            } else if (filePath.length >= (tabs[existingIdx].path || "").length) {
                tabs[existingIdx] = {
                    ...tabs[existingIdx],
                    path: filePath,
                    root: fileRoot || tabs[existingIdx].root,
                    title: basename(filePath),
                };
            }
        }
        return tabs;
    })();

    const handleCloseTab = (e: React.MouseEvent, tabToClose: OpenFileTab) => {
        e.stopPropagation();
        const currentTabs = effectiveTabs;
        const remainingTabs = currentTabs.filter((t) => !isSameWorkspaceTab(t, tabToClose));

        if (remainingTabs.length === 0) {
            setSessionFileSplit(sessionId, null);
            onClose();
            return;
        }

        const isCurrentActive = tabToClose.type === "miniProgram"
            ? (view === "miniProgram" && (activeAppId === tabToClose.appId || activeAppId === tabToClose.path.replace(/^mp:/, "")))
            : (view === "file" && isSameWorkspaceTab(tabToClose, { type: "file", path: filePath }));

        if (isCurrentActive) {
            const closedIndex = currentTabs.findIndex((t) => isSameWorkspaceTab(t, tabToClose));
            const nextTab = remainingTabs[Math.min(closedIndex, remainingTabs.length - 1)];
            if (nextTab.type === "miniProgram") {
                const nextAppId = nextTab.appId || nextTab.path.replace(/^mp:/, "");
                setSessionFileSplit(sessionId, {
                    path: nextTab.path,
                    type: "miniProgram",
                    appId: nextAppId,
                    title: nextTab.title,
                    isOpen: true,
                    tabs: remainingTabs,
                });
                openMiniProgram(nextAppId, nextTab.title);
            } else {
                setSessionFileSplit(sessionId, {
                    path: nextTab.path,
                    root: nextTab.root,
                    type: "file",
                    title: nextTab.title,
                    isOpen: true,
                    tabs: remainingTabs,
                });
                openFile(nextTab.path, nextTab.root);
            }
        } else {
            setSessionFileSplit(sessionId, {
                path: view === "miniProgram" ? `mp:${activeAppId}` : filePath,
                root: view === "file" ? fileRoot : undefined,
                type: view === "miniProgram" ? "miniProgram" : "file",
                appId: view === "miniProgram" ? (activeAppId || undefined) : undefined,
                isOpen: true,
                tabs: remainingTabs,
            });
        }
    };

    const getTabFileIcon = (fp: string) => {
        const ext = (fp || "").split(".").pop()?.toLowerCase() || "";
        if (ext === "md" || ext === "markdown" || ext === "txt") {
            return <FileText size={13} className="shrink-0 text-primary/80" />;
        }
        if (["js", "ts", "jsx", "tsx", "py", "html", "css", "json", "rs", "go"].includes(ext)) {
            return <FileCode size={13} className="shrink-0 text-amber-500/80" />;
        }
        if (["png", "jpg", "jpeg", "gif", "svg", "webp"].includes(ext)) {
            return <ImageIcon size={13} className="shrink-0 text-emerald-500/80" />;
        }
        if (["mp4", "webm", "ogg", "mov", "m4v", "mkv", "avi"].includes(ext)) {
            return <Film size={13} className="shrink-0 text-indigo-500/80" />;
        }
        if (["mp3", "wav", "m4a", "aac", "flac"].includes(ext)) {
            return <Music size={13} className="shrink-0 text-pink-500/80" />;
        }
        return <FileText size={13} className="shrink-0 opacity-70" />;
    };

    const getTabIcon = (tab: OpenFileTab) => {
        if (tab.type === "miniProgram") {
            const appId = tab.appId || tab.path.replace(/^mp:/, "");
            const app = miniPrograms.find((p) => p.id === appId);
            if (app) {
                const iconSrc = miniProgramIconSrc(app);
                if (iconSrc) {
                    return (
                        <img
                            src={iconSrc}
                            alt=""
                            className="size-3.5 rounded object-cover shrink-0"
                        />
                    );
                }
            }
            return <PackageOpen size={13} className="shrink-0 text-emerald-500" />;
        }
        return getTabFileIcon(tab.path);
    };
    const joinPath = (dir: string, name: string) => `${dir.replace(/[/\\]+$/, "")}/${name}`;
    const formatSize = (n: number) => {
        if (n < 1024) return `${n} B`;
        if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
        return `${(n / 1024 / 1024).toFixed(1)} MB`;
    };
    const friendlyFileError = (error?: string) => {
        if (!error) return "读取失败";
        if (error === "multiple matches") return "找到多个同名文件，请选择要打开的那个。";
        if (error === "not a file") {
            if (/^~(?=$|[/\\])/.test(filePath)) {
                return "找不到这个文件：已按用户主目录展开后仍不存在。";
            }
            return fileRoot || resolveWorkingDir
                ? "找不到这个文件，可能它只是消息里提到的文件名，或实际文件不在解析目录里。"
                : "找不到这个文件：当前聊天没有设置工作目录，无法解析相对文件名。";
        }
        return error;
    };

    // Map a filename to a type-specific icon + color, the way a real IDE does.
    const fileIconFor = (name: string) => {
        const ext = (name || "").split(".").pop()?.toLowerCase() || "";
        const map: Record<string, { Icon: typeof FileText; color: string }> = {
            // code
            ts: { Icon: FileCode, color: "text-sky-500" },
            tsx: { Icon: FileCode, color: "text-sky-500" },
            js: { Icon: FileCode, color: "text-yellow-500" },
            jsx: { Icon: FileCode, color: "text-yellow-500" },
            py: { Icon: FileCode, color: "text-blue-400" },
            go: { Icon: FileCode, color: "text-cyan-500" },
            rs: { Icon: FileCode, color: "text-orange-600" },
            java: { Icon: FileCode, color: "text-red-500" },
            html: { Icon: FileCode, color: "text-orange-500" },
            htm: { Icon: FileCode, color: "text-orange-500" },
            css: { Icon: FileCode, color: "text-blue-500" },
            scss: { Icon: FileCode, color: "text-pink-500" },
            sh: { Icon: FileCode, color: "text-emerald-500" },
            // data / config
            json: { Icon: FileJson, color: "text-amber-500" },
            yaml: { Icon: Settings, color: "text-amber-600" },
            yml: { Icon: Settings, color: "text-amber-600" },
            toml: { Icon: Settings, color: "text-amber-600" },
            env: { Icon: Settings, color: "text-emerald-600" },
            // images
            png: { Icon: ImageIcon, color: "text-violet-500" },
            jpg: { Icon: ImageIcon, color: "text-violet-500" },
            jpeg: { Icon: ImageIcon, color: "text-violet-500" },
            gif: { Icon: ImageIcon, color: "text-violet-500" },
            svg: { Icon: ImageIcon, color: "text-violet-400" },
            webp: { Icon: ImageIcon, color: "text-violet-500" },
            ico: { Icon: ImageIcon, color: "text-violet-500" },
            // video
            mp4: { Icon: Film, color: "text-indigo-500" },
            mov: { Icon: Film, color: "text-indigo-500" },
            webm: { Icon: Film, color: "text-indigo-500" },
            m4v: { Icon: Film, color: "text-indigo-500" },
            mkv: { Icon: Film, color: "text-indigo-500" },
            avi: { Icon: Film, color: "text-indigo-500" },
            // audio
            mp3: { Icon: Music, color: "text-pink-500" },
            wav: { Icon: Music, color: "text-pink-500" },
            m4a: { Icon: Music, color: "text-pink-500" },
            aac: { Icon: Music, color: "text-pink-500" },
            flac: { Icon: Music, color: "text-pink-500" },
            // archives
            zip: { Icon: FileArchive, color: "text-stone-500" },
            gz: { Icon: FileArchive, color: "text-stone-500" },
            tar: { Icon: FileArchive, color: "text-stone-500" },
        };
        return map[ext] || { Icon: FileText, color: "text-premium-text-tertiary" };
    };

    // Folders first, then files; each group alphabetically (locale-aware, case-insensitive).
    const sortEntries = (items: FsEntry[]) => [...items].sort((a, b) => {
        if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
        return a.name.localeCompare(b.name, undefined, { sensitivity: "base", numeric: true });
    });
    const sortedEntries = sortEntries(entries);

    const pickDir = async () => {
        try {
            // Anchor the native picker at the current working dir (or the folder being browsed).
            const anchor = (view === "tree" ? treePath : "") || resolveWorkingDir;
            const desktopPicker = window.ahubDesktop?.selectDirectory;
            const data = desktopPicker
                ? await desktopPicker(anchor)
                : await (async () => {
                    const url = anchor
                        ? `/api/select-directory?current=${encodeURIComponent(anchor)}`
                        : "/api/select-directory";
                    const res = await fetch(url);
                    return res.json();
                })();
            if (data && data.path) {
                wsClient.send({
                    type: "update_session",
                    data: { sessionId, updates: { workingDir: data.path } },
                });
            }
        } catch (err) {
            console.error("Failed to select directory:", err);
        }
    };

    const clearWorkingDir = () => {
        wsClient.send({
            type: "update_session",
            data: { sessionId, updates: { workingDir: "" } },
        });
        setTreeRoot("");
        setTreePath("");
        setFileRoot("");
        setFileOpenedFromTree(false);
        setView("main");
    };

    const openTree = async (dir: string, rootOverride?: string) => {
        setActiveAppId(null);
        let root = rootOverride ?? (treeRoot || resolveWorkingDir);
        if (isCloudMode && (!rootOverride || rootOverride === currentWorkingDir)) {
            root = cloudWorkspaceDir;
        }
        setTreeRoot(root);
        setView("tree");
        setTreePath(dir);
        setExpandedDirectories(new Set());
        setNestedEntries({});
        setLoadingDirectories(new Set());
        setLoadingTree(true);
        try {
            const res = await fetch(
                `/api/fs/list?path=${encodeURIComponent(dir)}&root=${encodeURIComponent(root)}`
            );
            const data = await res.json();
            setEntries(data.entries || []);
            if (data.path) setTreePath(data.path);
        } catch {
            setEntries([]);
        }
        setLoadingTree(false);
    };

    const toggleDirectory = async (dir: string) => {
        if (expandedDirectories.has(dir)) {
            setExpandedDirectories((previous) => {
                const next = new Set(previous);
                next.delete(dir);
                return next;
            });
            return;
        }

        setExpandedDirectories((previous) => new Set(previous).add(dir));
        if (nestedEntries[dir] || loadingDirectories.has(dir)) return;

        setLoadingDirectories((previous) => new Set(previous).add(dir));
        try {
            const root = treeRoot || resolveWorkingDir;
            const response = await fetch(
                `/api/fs/list?path=${encodeURIComponent(dir)}&root=${encodeURIComponent(root)}`
            );
            const data = await response.json();
            setNestedEntries((previous) => ({
                ...previous,
                [dir]: Array.isArray(data.entries) ? data.entries : [],
            }));
        } catch {
            setNestedEntries((previous) => ({ ...previous, [dir]: [] }));
        } finally {
            setLoadingDirectories((previous) => {
                const next = new Set(previous);
                next.delete(dir);
                return next;
            });
        }
    };

    const openFile = async (fp: string, rootOverride?: string, openedFromTree = false) => {
        setActiveAppId(null);
        let root = rootOverride ?? resolveWorkingDir;
        if (isCloudMode && (!rootOverride || rootOverride === currentWorkingDir)) {
            root = cloudWorkspaceDir;
        }
        if (filePath === fp && fileData && !fileData.error) {
            setView("file");
            return;
        }
        setView("file");
        setFilePath(fp);
        setFileRoot(root);
        setFileData(null);
        setFileOpenedFromTree(openedFromTree);
        setShowSource(false);
        setLoadingFile(true);
        let resolvedPath = fp;
        let resolvedRoot = root;
        let resolvedSize: number | undefined = undefined;
        try {
            const res = await fetch(
                `/api/fs/resolve?path=${encodeURIComponent(fp)}&root=${encodeURIComponent(root)}`
            );
            const data = await res.json();
            if (Array.isArray(data.matches) && data.matches.length > 1 && !data.path) {
                setFileData({ error: "multiple matches", matches: data.matches });
                setLoadingFile(false);
                return;
            }
            if (data.path) {
                resolvedPath = data.path;
                resolvedRoot = data.root || root;
                resolvedSize = typeof data.size === "number" ? data.size : undefined;
                setFilePath(resolvedPath);
                setFileRoot(resolvedRoot);
                if (data.is_dir) {
                    openTree(resolvedPath, resolvedRoot);
                    return;
                }
                setSessionFileSplit(sessionId, {
                    path: resolvedPath,
                    root: resolvedRoot,
                    type: "file",
                    title: basename(resolvedPath),
                    isOpen: true,
                });
                onActiveFileChange?.({ path: resolvedPath, root: resolvedRoot, type: "file" });
            } else if (data.error) {
                setFileData(data);
                setLoadingFile(false);
                return;
            }
        } catch {
            // Fall back to the original path; fs/read will surface the error.
        }
        onActiveFileChange?.({ path: resolvedPath, root: resolvedRoot, type: "file" });
        // PDF/images/video/audio render straight from the raw byte stream — no need to read text.
        const ext = (resolvedPath || "").split(".").pop()?.toLowerCase() || "";
        const isMediaStream = ext === "pdf" ||
            ["png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "bmp", "mp4", "webm", "ogg", "mov", "m4v", "mkv", "avi", "mp3", "wav", "m4a", "aac", "flac"].includes(ext);
        if (isMediaStream) {
            if (typeof resolvedSize === "number") {
                setFileData({ path: resolvedPath, size: resolvedSize, is_binary: true });
                setLoadingFile(false);
                return;
            }
            try {
                const res = await fetch(
                    `/api/fs/read?path=${encodeURIComponent(resolvedPath)}&root=${encodeURIComponent(resolvedRoot)}`
                );
                const data = await res.json();
                setFileData(data && !data.error ? data : { path: resolvedPath, is_binary: true });
            } catch {
                setFileData({ path: resolvedPath, is_binary: true });
            }
            setLoadingFile(false);
            return;
        }
        try {
            const res = await fetch(
                `/api/fs/read?path=${encodeURIComponent(resolvedPath)}&root=${encodeURIComponent(resolvedRoot)}`
            );
            const data = await res.json();
            // If the path is actually a directory, browse it as a tree instead.
            if (data && data.is_dir) {
                openTree(data.path || resolvedPath, resolvedRoot);
                return;
            }
            if (data?.path) {
                setFilePath(data.path);
            }
            setFileData(data);
        } catch {
            setFileData({ error: "读取失败" });
        }
        setLoadingFile(false);
    };

    // 自动清理 fsToast
    useEffect(() => {
        if (!fsToast) return;
        const timer = setTimeout(() => setFsToast(null), 2500);
        return () => clearTimeout(timer);
    }, [fsToast]);

    // 点击页面任意位置或按 ESC 键时关闭文件右键菜单
    useEffect(() => {
        if (!treeContextMenu) return;
        const handleDown = (e: MouseEvent) => {
            const el = (e.target as HTMLElement)?.closest?.("[data-tree-context-menu]");
            if (!el) {
                setTreeContextMenu(null);
            }
        };
        const handleKeyDown = (e: KeyboardEvent) => {
            if (e.key === "Escape") setTreeContextMenu(null);
        };
        window.addEventListener("mousedown", handleDown);
        window.addEventListener("keydown", handleKeyDown);
        return () => {
            window.removeEventListener("mousedown", handleDown);
            window.removeEventListener("keydown", handleKeyDown);
        };
    }, [treeContextMenu]);

    const refreshDirectory = async (dirToRefresh: string) => {
        const root = treeRoot || resolveWorkingDir;
        try {
            const res = await fetch(
                `/api/fs/list?path=${encodeURIComponent(dirToRefresh)}&root=${encodeURIComponent(root)}`
            );
            const data = await res.json();
            const nextEntries = Array.isArray(data.entries) ? data.entries : [];
            if (dirToRefresh === treePath) {
                setEntries(nextEntries);
            } else {
                setNestedEntries((prev) => ({
                    ...prev,
                    [dirToRefresh]: nextEntries,
                }));
            }
        } catch {
            // ignore
        }
    };

    const handleCopyEntryPath = async (p: string) => {
        setTreeContextMenu(null);
        try {
            await navigator.clipboard.writeText(p);
            setFsToast({ message: "已复制路径到剪贴板", type: "success" });
        } catch {
            setFsToast({ message: "复制路径失败", type: "error" });
        }
    };

    const openCreateDialog = (type: "file" | "dir", parentDir: string) => {
        setTreeContextMenu(null);
        setFsCreateDialog({
            open: true,
            type,
            parentDir,
            name: "",
            error: undefined,
            submitting: false,
        });
    };

    const handleCreateSubmit = async () => {
        const name = fsCreateDialog.name.trim();
        if (!name) {
            setFsCreateDialog((prev) => ({ ...prev, error: "名称不能为空" }));
            return;
        }
        if (name.includes("/") || name.includes("\\") || name === "." || name === "..") {
            setFsCreateDialog((prev) => ({ ...prev, error: "名称不能包含路径分隔符" }));
            return;
        }
        setFsCreateDialog((prev) => ({ ...prev, submitting: true, error: undefined }));
        const root = treeRoot || resolveWorkingDir;
        const targetPath = joinPath(fsCreateDialog.parentDir, name);
        const endpoint = fsCreateDialog.type === "file" ? "/api/fs/create-file" : "/api/fs/create-dir";
        try {
            const res = await fetch(endpoint, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ path: targetPath, root }),
            });
            const data = await res.json();
            if (data.success) {
                const parent = fsCreateDialog.parentDir;
                const wasFile = fsCreateDialog.type === "file";
                setFsCreateDialog({ open: false, type: "file", parentDir: "", name: "" });
                await refreshDirectory(parent);
                if (parent !== treePath) {
                    setExpandedDirectories((prev) => new Set(prev).add(parent));
                }
                setFsToast({
                    message: `${wasFile ? "文件" : "文件夹"}“${name}”创建成功`,
                    type: "success",
                });
                if (wasFile) {
                    openFile(targetPath, root, true);
                }
            } else {
                setFsCreateDialog((prev) => ({ ...prev, submitting: false, error: data.error || "创建失败" }));
            }
        } catch (err: any) {
            setFsCreateDialog((prev) => ({ ...prev, submitting: false, error: err?.message || "网络请求失败" }));
        }
    };

    const openRenameDialog = (entry: FsEntry, entryPath: string, parentDir: string) => {
        setTreeContextMenu(null);
        setFsRenameDialog({
            open: true,
            targetPath: entryPath,
            parentDir,
            oldName: entry.name,
            newName: entry.name,
            isDir: !!entry.is_dir,
            error: undefined,
            submitting: false,
        });
    };

    const handleRenameSubmit = async () => {
        const newName = fsRenameDialog.newName.trim();
        if (!newName) {
            setFsRenameDialog((prev) => ({ ...prev, error: "新名称不能为空" }));
            return;
        }
        if (newName === fsRenameDialog.oldName) {
            setFsRenameDialog((prev) => ({ ...prev, open: false }));
            return;
        }
        if (newName.includes("/") || newName.includes("\\") || newName === "." || newName === "..") {
            setFsRenameDialog((prev) => ({ ...prev, error: "新名称不能包含路径分隔符" }));
            return;
        }
        setFsRenameDialog((prev) => ({ ...prev, submitting: true, error: undefined }));
        const root = treeRoot || resolveWorkingDir;
        try {
            const res = await fetch("/api/fs/rename", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    path: fsRenameDialog.targetPath,
                    new_name: newName,
                    root,
                }),
            });
            const data = await res.json();
            if (data.success) {
                const parent = fsRenameDialog.parentDir;
                const oldPath = fsRenameDialog.targetPath;
                const newPath = data.new_path || joinPath(parent, newName);
                setFsRenameDialog((prev) => ({ ...prev, open: false }));
                await refreshDirectory(parent);

                // 如果被重命名的是当前打开的文件或在 tabs 中
                if (filePath === oldPath) {
                    setFilePath(newPath);
                }
                const updatedTabs = effectiveTabs.map((t) => {
                    if (t.type === "file" && t.path === oldPath) {
                        return { ...t, path: newPath, title: newName };
                    }
                    return t;
                });
                if (updatedTabs.some((t) => t.path === newPath)) {
                    setSessionFileSplit(sessionId, {
                        path: filePath === oldPath ? newPath : filePath,
                        root: fileRoot,
                        type: "file",
                        title: filePath === oldPath ? newName : basename(filePath),
                        isOpen: true,
                        tabs: updatedTabs,
                    });
                }
                setFsToast({ message: "重命名成功", type: "success" });
            } else {
                setFsRenameDialog((prev) => ({ ...prev, submitting: false, error: data.error || "重命名失败" }));
            }
        } catch (err: any) {
            setFsRenameDialog((prev) => ({ ...prev, submitting: false, error: err?.message || "网络请求失败" }));
        }
    };

    const openDeleteDialog = (entry: FsEntry, entryPath: string, parentDir: string) => {
        setTreeContextMenu(null);
        setFsDeleteDialog({
            open: true,
            targetPath: entryPath,
            parentDir,
            name: entry.name,
            isDir: !!entry.is_dir,
            submitting: false,
        });
    };

    const handleDeleteSubmit = async () => {
        setFsDeleteDialog((prev) => ({ ...prev, submitting: true }));
        const root = treeRoot || resolveWorkingDir;
        const targetPath = fsDeleteDialog.targetPath;
        const parent = fsDeleteDialog.parentDir;
        const deletedName = fsDeleteDialog.name;
        try {
            const res = await fetch("/api/fs/delete", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ path: targetPath, root }),
            });
            const data = await res.json();
            if (data.success) {
                setFsDeleteDialog((prev) => ({ ...prev, open: false }));
                await refreshDirectory(parent);

                // 如果被删除的文件正在打开
                const currentTabs = effectiveTabs;
                const tabToClose = currentTabs.find((t) => t.type === "file" && (t.path === targetPath || t.path.startsWith(targetPath + "/")));
                if (tabToClose) {
                    handleCloseTab({ stopPropagation: () => {} } as any, tabToClose);
                } else if (filePath === targetPath) {
                    setView("tree");
                    setFilePath("");
                    setFileData(null);
                }
                setFsToast({ message: `已删除“${deletedName}”`, type: "success" });
            } else {
                setFsDeleteDialog((prev) => ({ ...prev, submitting: false }));
                setFsToast({ message: data.error || "删除失败", type: "error" });
            }
        } catch (err: any) {
            setFsDeleteDialog((prev) => ({ ...prev, submitting: false }));
            setFsToast({ message: err?.message || "网络请求失败", type: "error" });
        }
    };

    const handleItemContextMenu = (
        e: React.MouseEvent,
        entry: FsEntry,
        entryPath: string,
        parentPath: string
    ) => {
        e.preventDefault();
        e.stopPropagation();
        menuOpenedAtRef.current = Date.now();
        const menuWidth = 176;
        const menuHeight = entry.is_dir ? 210 : 140;
        const x = Math.max(10, Math.min(e.clientX, window.innerWidth - menuWidth - 10));
        const y = Math.max(10, Math.min(e.clientY, window.innerHeight - menuHeight - 10));
        setTreeContextMenu({
            visible: true,
            x,
            y,
            target: {
                type: "item",
                entry,
                entryPath,
                parentPath,
            },
        });
    };

    const handleBlankContextMenu = (e: React.MouseEvent, currentTreePath: string) => {
        e.preventDefault();
        e.stopPropagation();
        menuOpenedAtRef.current = Date.now();
        const menuWidth = 176;
        const menuHeight = 150;
        const x = Math.max(10, Math.min(e.clientX, window.innerWidth - menuWidth - 10));
        const y = Math.max(10, Math.min(e.clientY, window.innerHeight - menuHeight - 10));
        setTreeContextMenu({
            visible: true,
            x,
            y,
            target: {
                type: "blank",
                parentPath: currentTreePath,
            },
        });
    };

    const renderTreeEntries = (items: FsEntry[], parentPath: string, depth = 0) =>
        sortEntries(items).map((entry) => {
            const entryPath = joinPath(parentPath, entry.name);
            const isExpanded = expandedDirectories.has(entryPath);
            const isLoading = loadingDirectories.has(entryPath);
            const childEntries = nestedEntries[entryPath];
            const { Icon, color } = entry.is_dir
                ? { Icon: isExpanded ? FolderOpen : Folder, color: "text-premium-primary" }
                : fileIconFor(entry.name);

            return (
                <div key={entryPath}>
                    <button
                        type="button"
                        onClick={(e) => {
                            if (e.ctrlKey || e.button !== 0) return;
                            entry.is_dir ? toggleDirectory(entryPath) : openFile(entryPath, undefined, true);
                        }}
                        onContextMenu={(e) => handleItemContextMenu(e, entry, entryPath, parentPath)}
                        onPointerDown={(e) => {
                            if (e.ctrlKey && e.button === 0) {
                                e.preventDefault();
                                e.stopPropagation();
                                handleItemContextMenu(e as any, entry, entryPath, parentPath);
                            }
                        }}
                        className="group mx-1 flex w-[calc(100%_-_0.5rem)] items-center gap-2.5 rounded-md py-1.5 pr-4 text-left transition-colors hover:bg-premium-bg-hover"
                        style={{ paddingLeft: `${16 + depth * 16}px` }}
                    >
                        <Icon size={16} className={`${color} flex-shrink-0`} fill={entry.is_dir ? "currentColor" : "none"} fillOpacity={entry.is_dir ? 0.15 : 1} />
                        <span className="text-[13px] text-premium-text-primary truncate flex-1">{entry.name}</span>
                        {entry.is_dir ? (
                            isLoading ? (
                                <Loader2 size={14} className="text-premium-text-tertiary/50 flex-shrink-0 animate-spin" />
                            ) : isExpanded ? (
                                <ChevronDown size={14} className="text-premium-text-tertiary/50 flex-shrink-0" />
                            ) : (
                                <ChevronRight size={14} className="text-premium-text-tertiary/50 flex-shrink-0 group-hover:translate-x-0.5 transition-transform" />
                            )
                        ) : (
                            <span className="text-[11px] tabular-nums text-premium-text-tertiary flex-shrink-0">{formatSize(entry.size)}</span>
                        )}
                    </button>
                    {entry.is_dir && isExpanded && !isLoading && childEntries && (
                        childEntries.length > 0 ? (
                            renderTreeEntries(childEntries, entryPath, depth + 1)
                        ) : (
                            <div
                                onContextMenu={(e) => {
                                    e.preventDefault();
                                    e.stopPropagation();
                                    handleBlankContextMenu(e, entryPath);
                                }}
                                className="py-1 text-[11px] text-premium-text-tertiary"
                                style={{ paddingLeft: `${48 + depth * 16}px` }}
                            >
                                空文件夹
                            </div>
                        )
                    )}
                </div>
            );
        });

    // Open a file/dir referenced from chat. Resolves relative paths against the working
    // dir; absolute paths are read directly (scoped to their own parent folder).
    const openFileFromChat = (raw: string, rootHint?: string) => {
        const { path } = parseFileReference(raw);
        const isHomePath = /^~(?=$|[/\\])/.test(path);
        const isAbsolute = /^(\/|[A-Za-z]:[/\\])/.test(path);
        const base = (isCloudMode ? cloudWorkspaceDir : rootHint) || resolveWorkingDir || "";
        const root = isHomePath ? "" : isAbsolute ? parentDir(path) : base;
        openFile(path, root, false);
    };

    const openMiniProgram = (appId: string, titleHint?: string) => {
        if (!appId) return;
        setActiveAppId(appId);
        setView("miniProgram");
        const app = miniPrograms.find((p) => p.id === appId);
        const title = titleHint || app?.name || appId;
        onActiveFileChange?.({
            path: `mp:${appId}`,
            type: "miniProgram",
            appId,
            title,
        });
    };

    const currentFileRequest = () => {
        if (view === "miniProgram" && activeAppId) {
            return { path: `mp:${activeAppId}` };
        }
        if (view === "tree" && treePath) {
            return { path: treePath, root: treeRoot || resolveWorkingDir };
        }
        if (view === "file" && filePath) {
            return { path: filePath, root: fileRoot || resolveWorkingDir };
        }
        return undefined;
    };

    // A file or mini-program was clicked in chat: jump straight to its content.
    useEffect(() => {
        if (requestNonce) {
            if (requestType === "miniProgram" || requestFilePath?.startsWith("mp:") || requestAppId) {
                const targetAppId = requestAppId || requestFilePath?.replace(/^mp:/, "") || "";
                openMiniProgram(targetAppId, requestTitle);
            } else if (requestFilePath) {
                openFileFromChat(requestFilePath, requestFileRoot);
            }
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [requestNonce]);

    const goBack = () => {
        if (view === "miniProgram") {
            setView("main");
            return;
        }
        if (view === "file") {
            openTree(parentDir(filePath));
            return;
        }
        if (view === "tree") {
            const root = (treeRoot || resolveWorkingDir).replace(/[/\\]+$/, "");
            const cur = treePath.replace(/[/\\]+$/, "");
            if (cur.length > root.length && cur.startsWith(root)) {
                openTree(parentDir(cur));
            } else {
                setView("main");
            }
        }
    };

    const handleSaveAnnouncement = () => {
        wsClient.send({
            type: "update_session",
            data: {
                sessionId,
                updates: {
                    description: announcementText
                }
            }
        });
        setShowAnnouncementDialog(false);
    };

    const openAnnouncementDialog = () => {
        setAnnouncementText(currentAnnouncement);
        setShowAnnouncementDialog(true);
    };

    const openGroupNameDialog = () => {
        setGroupName(session.name);
        setShowGroupNameDialog(true);
    };

    const handleSaveGroupName = async () => {
        const nextName = groupName.trim();
        if (!nextName || nextName === session.name) {
            setShowGroupNameDialog(false);
            return;
        }

        // 1. 立即乐观更新全局 Store 中的会话名称与局部详情
        useEdenStore.getState().updateSession(sessionId, { name: nextName });
        setCloudGroupDetail((prev: any) => (prev ? { ...prev, name: nextName } : prev));
        setShowGroupNameDialog(false);

        // 2. 如果是云端/混合群聊，持久化到云端中枢数据库并同步群列表
        if (isCloudGroup) {
            try {
                await groupsAPI.updateGroup(sessionId, { name: nextName });
                await useEdenStore.getState().syncCloudGroups();
            } catch (err) {
                console.error("[SessionDetails] updateGroup error:", err);
            }
        }

        // 3. 通知本地 WebSocket 同步与跨设备镜像
        wsClient.send({
            type: "update_session",
            data: {
                sessionId,
                updates: { name: nextName },
            },
        });
    };

    // 云端/混合群聊详情（拉取真实人类好友成员）
    const [cloudGroupDetail, setCloudGroupDetail] = useState<any>(null);
    const isCloudGroup = Boolean(
        session?.id?.startsWith("grp_") || (session?.metadata as any)?.channel === "group"
    );

    useEffect(() => {
        if (!session) return;
        if (isCloudGroup) {
            groupsAPI.getGroupDetail(session.id)
                .then((detail) => {
                    if (detail) setCloudGroupDetail(detail);
                })
                .catch((err) => {
                    console.debug("[SessionDetails] getGroupDetail error:", err);
                });
        } else {
            setCloudGroupDetail(null);
        }
    }, [session?.id, isCloudGroup]);

    const sessionUsers: Array<{ userId: string; displayName?: string; name?: string; avatar?: string; role?: string }> =
        cloudGroupDetail?.users || (session.metadata as any)?.users || [];

    const filteredSessionUsers = memberQuery.trim()
        ? sessionUsers.filter((u) =>
            fuzzyMatchFields([u.displayName, u.name, u.userId], memberQuery)
          )
        : sessionUsers;

    const knownUserIds = new Set<string>([
        ...sessionUsers.map((u: any) => u.userId || u.id).filter(Boolean),
    ]);
    const isUserIdentifier = (id: string) => {
        if (!id || typeof id !== "string") return false;
        return id.startsWith("u_") || knownUserIds.has(id);
    };

    const cloudAgentIds: string[] = (cloudGroupDetail?.agents || []).map((a: any) => a?.agentId || a?.id).filter(Boolean);
    const rawMemberIds: string[] = session.type === "group"
        ? ((session as any).memberIds || []).filter((id: string) => !isUserIdentifier(id))
        : ((session as any).agentId && !isUserIdentifier((session as any).agentId) ? [(session as any).agentId] : []);
    const memberIds = [...new Set([...rawMemberIds, ...cloudAgentIds])].filter((id) => !isUserIdentifier(id));
    const orchestratorId = (session as any).orchestratorId;
    const allMemberIds = (orchestratorId && !isUserIdentifier(orchestratorId) ? [...new Set([orchestratorId, ...memberIds])] : memberIds).filter(Boolean);

    const rawCloudAgents: any[] = cloudGroupDetail?.agents || (session.metadata as any)?.agents || [];
    const currentUserId = (useAuthStore as any)?.getState()?.user?.id;
    const sessionMembers = allMemberIds
        .filter((aid) => !isUserIdentifier(aid))
        .map((aid) => {
            const aidStr = typeof aid === "string" ? aid : String(aid || "");
            const cloudAgent = rawCloudAgents.find((a: any) => (a?.agentId || a?.id) === aid);
            const localAgent = agents.find((a) => a.id === aid);
            const effectiveOwnerUserId = cloudAgent?.ownerUserId || (session as any)?.ownerUserId || (session.metadata as any)?.ownerUserId;
            const isMine = cloudAgent?.isMine !== undefined
                ? Boolean(cloudAgent.isMine)
                : (effectiveOwnerUserId ? effectiveOwnerUserId === currentUserId : (localAgent ? !isCloudGroup : true));

            if (cloudAgent) {
                return {
                    id: cloudAgent.agentId || cloudAgent.id || aid,
                    name: cloudAgent.name || localAgent?.name || aidStr || "智能体",
                    avatar: cloudAgent.avatar || localAgent?.avatar || "",
                    type: cloudAgent.type || localAgent?.type || "agent",
                    description: cloudAgent.description || (isCloudGroup ? (isMine ? "我的智能体" : "好友的智能体") : localAgent?.description || "群聊智能体"),
                    ownerUserId: effectiveOwnerUserId,
                    isMine,
                } as any;
            }
            if (localAgent) {
                return {
                    ...localAgent,
                    description: isCloudGroup ? (isMine ? "我的智能体" : "好友的智能体") : localAgent.description,
                    ownerUserId: effectiveOwnerUserId,
                    isMine,
                };
            }
            if (isCloudGroup) return null;
            return {
                id: aid,
                name: aidStr ? (aidStr.split("@")[0] || aidStr) : "智能体",
                avatar: "",
                type: "agent",
                description: "群聊智能体",
                ownerUserId: effectiveOwnerUserId,
                isMine: false,
            } as any;
        })
        .filter(Boolean) as any[];
    const enrichedSessionMembers = sessionMembers.map((agent) => {
        const ownership = resolveAgentOwnership(
            agent,
            sessionUsers.map((u) => ({ id: u.userId, name: u.displayName || u.name, type: "user" })),
            true
        );
        const hostDesc = ownership.ownerName
            ? (agent.isMine ? "我的智能体" : `${ownership.ownerName}的智能体`)
            : agent.description;
        return {
            ...agent,
            displayName: ownership.displayName,
            mentionText: ownership.mentionText,
            description: isCloudGroup ? hostDesc : agent.description,
        };
    });
    const filteredSessionMembers = memberQuery.trim()
        ? enrichedSessionMembers.filter((agent) =>
            fuzzyMatchFields([agent.displayName || agent.name, agent.name, agent.id], memberQuery)
        )
        : enrichedSessionMembers;

    // Agents eligible to invite: everyone not already a member (orchestrator excluded —
    // it is infrastructure, not a chat participant).
    const addableAgents = agents.filter(
        (agent) => !allMemberIds.includes(agent.id) && agent.id !== orchestratorId
    );
    const filteredAddableAgents = addMemberQuery.trim()
        ? addableAgents.filter((agent) =>
            fuzzyMatchFields([agent.name, agent.id], addMemberQuery)
        )
        : addableAgents;

    const openAddMember = () => {
        setPendingMemberIds(new Set());
        setAddMemberQuery("");
        setShowAddMember(true);
    };

    const togglePendingMember = (agentId: string) => {
        setPendingMemberIds((prev) => {
            const next = new Set(prev);
            next.has(agentId) ? next.delete(agentId) : next.add(agentId);
            return next;
        });
    };

    const handleAddMembers = async () => {
        if (pendingMemberIds.size === 0) {
            setShowAddMember(false);
            return;
        }

        const nextMemberIds = [...new Set([...memberIds, ...pendingMemberIds])];
        const isCloudGroup = sessionId.startsWith("grp_") || (session?.metadata as any)?.channel === "group";

        // 1. 如果是云端/混合群聊，必须向云端网关提交加入新成员
        if (isCloudGroup) {
            const addedAgentList = agents
                .filter((a) => pendingMemberIds.has(a.id))
                .map((a) => ({ id: a.id, name: a.name, avatar: a.avatar }));

            try {
                await groupsAPI.inviteMembers(sessionId, {
                    memberAgents: addedAgentList,
                });
                // 重新同步云端群列表
                await useEdenStore.getState().syncCloudGroups();
                // 重新拉取当前群详情更新本地状态
                const updatedDetail = await groupsAPI.getGroupDetail(sessionId);
                if (updatedDetail) {
                    setCloudGroupDetail(updatedDetail);
                }
            } catch (err) {
                console.error("[SessionDetails] inviteMembers error:", err);
            }
        }

        // 2. 本地 Store 与 WebSocket 同步
        useEdenStore.getState().updateSession(sessionId, {
            memberIds: nextMemberIds,
            memberCount: (session?.memberCount || memberIds.length) + pendingMemberIds.size,
        });

        wsClient.send({
            type: "update_session",
            data: { sessionId, updates: { memberIds: nextMemberIds } },
        });

        setShowAddMember(false);
    };

    const isChatDetailsView = view !== "miniProgram";
    const drawerStorageKey = isChatDetailsView
        ? "sessionChatDetailsPanelWidth"
        : "sessionWorkspacePanelWidth";
    const drawerDefaultWidth = isChatDetailsView ? 320 : 560;
    const drawerMinWidth = isChatDetailsView ? 260 : 360;

    return (
        <>
            <DockedPanel
                isOpen={isOpen}
                mode={embedded ? "embedded" : panelIsLeftDock ? "left" : "right"}
                onClose={onClose}
                leftDockWidth={leftDockWidth}
                storageKey={drawerStorageKey}
                defaultWidth={drawerDefaultWidth}
                minWidth={drawerMinWidth}
                className={!embedded && !panelIsLeftDock ? "!shadow-xl" : undefined}
            >
                        {/* Header（内嵌到统一右侧工作区时隐藏，避免与外层标签栏形成双行 Header） */}
                        {!embedded && (
                        <div className={`px-4 flex items-center justify-between bg-premium-bg-main border-b border-premium-border/60 sticky top-0 z-10 [-webkit-app-region:no-drag] ${
                            !embedded && panelIsLeftDock ? "h-[70px] pt-4 pb-2" : "h-14"
                        }`}>
                            <div className="flex items-center gap-1.5 min-w-0 flex-1 overflow-hidden mr-2">
                                {(view === "tree" || (view === "file" && fileOpenedFromTree)) && (
                                    <MobileBackButton
                                        onClick={goBack}
                                        className="relative z-20 h-8 w-8 shrink-0 text-premium-text-secondary hover:text-premium-text-primary [-webkit-app-region:no-drag]"
                                    />
                                )}
                                {(view === "file" || view === "miniProgram") && effectiveTabs.length > 0 ? (
                                    <div
                                        role="tablist"
                                        aria-label="打开的工作区列表"
                                        className="flex min-w-0 flex-1 items-center gap-1.5 overflow-x-auto nice-scrollbar py-1 pr-1"
                                    >
                                        {effectiveTabs.map((tab) => {
                                            const tabIdentifier = getTabKey(tab);
                                            const isActive = tab.type === "miniProgram"
                                                ? (view === "miniProgram" && (activeAppId === tab.appId || activeAppId === tab.path.replace(/^mp:/, "")))
                                                : (view === "file" && isSameWorkspaceTab(tab, { type: "file", path: filePath }));
                                            const app = tab.type === "miniProgram" ? miniPrograms.find((p) => p.id === (tab.appId || tab.path.replace(/^mp:/, ""))) : null;
                                            const label = tab.title || app?.name || (tab.type === "miniProgram" ? (tab.appId || "小程序") : basename(tab.path));
                                            return (
                                                <div
                                                    key={tabIdentifier}
                                                    className={`group flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2.5 transition-colors border border-transparent ${
                                                        isActive
                                                            ? "bg-[color-mix(in_srgb,var(--color-primary)_15%,var(--color-background))] text-primary font-medium"
                                                            : "text-premium-text-tertiary hover:bg-primary/[0.06] hover:text-premium-text-primary"
                                                    }`}
                                                >
                                                    <button
                                                        type="button"
                                                        role="tab"
                                                        aria-selected={isActive}
                                                        onClick={() => {
                                                            if (isActive) return;
                                                            if (tab.type === "miniProgram") {
                                                                const targetAppId = tab.appId || tab.path.replace(/^mp:/, "");
                                                                setSessionFileSplit(sessionId, {
                                                                    path: tab.path,
                                                                    type: "miniProgram",
                                                                    appId: targetAppId,
                                                                    title: tab.title,
                                                                    isOpen: true,
                                                                    tabs: effectiveTabs,
                                                                });
                                                                openMiniProgram(targetAppId, tab.title);
                                                            } else {
                                                                setSessionFileSplit(sessionId, {
                                                                    path: tab.path,
                                                                    root: tab.root,
                                                                    type: "file",
                                                                    title: tab.title,
                                                                    isOpen: true,
                                                                    tabs: effectiveTabs,
                                                                });
                                                                openFile(tab.path, tab.root);
                                                            }
                                                        }}
                                                        title={label}
                                                        className="flex items-center gap-1.5 min-w-0 max-w-[130px] sm:max-w-[170px] truncate text-left text-xs outline-none"
                                                    >
                                                        {getTabIcon(tab)}
                                                        <span className="truncate">{label}</span>
                                                        {isActive && isFileDirty && (
                                                            <span className="size-1.5 rounded-full bg-primary shrink-0 animate-pulse" title="有未保存的修改" />
                                                        )}
                                                    </button>
                                                    <button
                                                        type="button"
                                                        onClick={(e) => handleCloseTab(e, tab)}
                                                        title={`关闭 ${label}`}
                                                        aria-label={`关闭 ${label}`}
                                                        className={`flex size-4 shrink-0 items-center justify-center rounded transition-colors ${
                                                            isActive
                                                                ? "text-primary/70 hover:bg-primary/20 hover:text-primary"
                                                                : "text-premium-text-tertiary hover:bg-premium-border/70 hover:text-premium-text-primary opacity-80 group-hover:opacity-100"
                                                        }`}
                                                    >
                                                        <X size={11} />
                                                    </button>
                                                </div>
                                            );
                                        })}
                                    </div>
                                ) : (
                                    <h3 className="text-[15px] font-medium text-premium-text-primary truncate">
                                        {view === "main"
                                            ? "聊天详情"
                                            : view === "tree"
                                            ? (treePath.includes("Eden的云端工作空间") ? "Eden的云端工作空间" : basename(treePath))
                                            : view === "miniProgram"
                                            ? (miniPrograms.find((p) => p.id === activeAppId)?.name || activeAppId || "小程序")
                                            : basename(filePath)}
                                    </h3>
                                )}
                            </div>
                            <div className="flex items-center gap-0.5 flex-shrink-0">
                                {view === "miniProgram" && (
                                    <button
                                        onClick={() => setMiniProgramRefreshNonce((n) => n + 1)}
                                        title="重新加载小程序"
                                        className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-foreground hover:bg-accent transition-colors [-webkit-app-region:no-drag]"
                                    >
                                        <RefreshCw size={15} />
                                    </button>
                                )}
                                {view === "file" && (isMd || isHtml) && fileData && !fileData.error && !fileData.is_binary && (
                                    <button
                                        onClick={() => {
                                            if (showSource && editContent !== lastSavedContentRef.current) {
                                                if (autoSaveTimerRef.current) clearTimeout(autoSaveTimerRef.current);
                                                triggerAutoSave(editContent);
                                            }
                                            setShowSource((s) => !s);
                                        }}
                                        title={showSource ? "预览渲染效果" : "查看源码并编辑"}
                                        className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
                                    >
                                        {showSource ? <Eye size={17} /> : <Code2 size={17} />}
                                    </button>
                                )}
                                {!embedded && view !== "main" && (
                                    <button
                                        onClick={() => {
                                            setPreferredSessionDetailsDisplayMode("rightDock");
                                            if (onDockToSplit) onDockToSplit(currentFileRequest());
                                        }}
                                        title="并排展示到右侧"
                                        className="w-8 h-8 flex items-center justify-center rounded-lg text-muted-foreground hover:text-foreground hover:bg-accent transition-colors [-webkit-app-region:no-drag]"
                                    >
                                        <PanelRightOpen size={17} />
                                    </button>
                                )}
                                <button
                                    onClick={onClose}
                                    title="关闭"
                                    className="w-8 h-8 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-accent transition-colors [-webkit-app-region:no-drag]"
                                >
                                    <X size={17} />
                                </button>
                            </div>
                        </div>
                        )}

                        {/* 内嵌模式下进入文件预览时的轻量悬浮返回/源码切换按钮 */}
                        {embedded && view === "file" && (fileOpenedFromTree || ((isMd || isHtml) && fileData && !fileData.error && !fileData.is_binary)) && (
                            <div className="absolute right-3 top-2 z-20 flex items-center gap-1 rounded-lg bg-background/85 backdrop-blur-md border border-premium-border/60 px-1 py-0.5 shadow-sm">
                                {fileOpenedFromTree && (
                                    <button
                                        type="button"
                                        onClick={goBack}
                                        title="返回文件列表"
                                        className="h-7 px-2 rounded-md text-xs text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
                                    >
                                        返回列表
                                    </button>
                                )}
                                {(isMd || isHtml) && fileData && !fileData.error && !fileData.is_binary && (
                                    <button
                                        type="button"
                                        onClick={() => {
                                            if (showSource && editContent !== lastSavedContentRef.current) {
                                                if (autoSaveTimerRef.current) clearTimeout(autoSaveTimerRef.current);
                                                triggerAutoSave(editContent);
                                            }
                                            setShowSource((s) => !s);
                                        }}
                                        title={showSource ? "预览渲染效果" : "查看源码并编辑"}
                                        className="w-7 h-7 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
                                    >
                                        {showSource ? <Eye size={15} /> : <Code2 size={15} />}
                                    </button>
                                )}
                            </div>
                        )}

                        {/* Content */}
                        <div
                            className={`chat-message-scrollbar flex-1 flex flex-col min-h-0 ${
                                view === "file" && (isPdf || isImage || isVideo || isAudio)
                                    ? "overflow-hidden"
                                    : view === "file"
                                    ? (isMd && !showSource ? "overflow-y-auto pb-10" : "overflow-hidden h-full")
                                    : view === "miniProgram"
                                    ? "overflow-hidden"
                                    : view === "tree"
                                    ? "overflow-y-auto"
                                    : "overflow-y-auto pb-10"
                            }`}
                            onContextMenu={view === "tree" ? (e) => handleBlankContextMenu(e, treePath) : undefined}
                            onPointerDown={view === "tree" ? (e) => {
                                if (e.ctrlKey && e.button === 0) {
                                    handleBlankContextMenu(e as any, treePath);
                                }
                            } : undefined}
                        >
                          {view === "miniProgram" && activeAppId ? (
                            <div className="w-full h-full relative min-h-0 bg-premium-bg-secondary/30 flex flex-col">
                                <MiniProgramWorkspace
                                    key={`${activeAppId}-${miniProgramRefreshNonce}`}
                                    appId={activeAppId}
                                    sessionId={sessionId}
                                    dockSide={panelIsLeftDock ? "left" : "right"}
                                    hideHeader={true}
                                    onClose={() => {
                                        handleCloseTab(
                                            { stopPropagation: () => {} } as any,
                                            { type: "miniProgram", path: `mp:${activeAppId}`, appId: activeAppId }
                                        );
                                    }}
                                />
                            </div>
                          ) : view === "tree" ? (
                            <div
                                className="min-h-full flex-1 flex flex-col cursor-default"
                                onContextMenu={(e) => handleBlankContextMenu(e, treePath)}
                            >
                                {loadingTree ? (
                                    <div className="flex flex-col items-center justify-center gap-2 py-16 text-premium-text-tertiary">
                                        <Loader2 size={22} className="animate-spin" />
                                        <span className="text-[13px]">加载中...</span>
                                    </div>
                                ) : entries.length === 0 ? (
                                    <div
                                        className="flex flex-col items-center justify-center gap-2 py-16 text-premium-text-tertiary flex-1 select-none"
                                        onContextMenu={(e) => handleBlankContextMenu(e, treePath)}
                                        onPointerDown={(e) => {
                                            if (e.ctrlKey && e.button === 0) {
                                                handleBlankContextMenu(e as any, treePath);
                                            }
                                        }}
                                    >
                                        <FolderOpen size={32} className="opacity-40" />
                                        <span className="text-[13px]">{treePath.includes("Eden的云端工作空间") ? "云端工作空间暂无文件" : "空文件夹"}</span>
                                        {treePath.includes("Eden的云端工作空间") ? (
                                            <span className="text-xs text-premium-text-tertiary/80 max-w-[220px] text-center px-4">
                                                让 Eden 编写代码或生成文件后，将实时在此展示
                                            </span>
                                        ) : (
                                            <span className="text-xs text-premium-text-tertiary/80 max-w-[220px] text-center px-4">
                                                右键空白处可新建文件或文件夹
                                            </span>
                                        )}
                                    </div>
                                ) : (
                                    <div className="py-1 flex-1 flex flex-col min-h-full">
                                        <div className="flex-shrink-0">
                                            {renderTreeEntries(sortedEntries, treePath)}
                                        </div>
                                        {/* 树下方撑满剩余空间的空白点击区域 */}
                                        <div
                                            className="flex-1 min-h-[160px] w-full cursor-default"
                                            onContextMenu={(e) => handleBlankContextMenu(e, treePath)}
                                            onPointerDown={(e) => {
                                                if (e.ctrlKey && e.button === 0) {
                                                    e.preventDefault();
                                                    e.stopPropagation();
                                                    handleBlankContextMenu(e as any, treePath);
                                                }
                                            }}
                                        />
                                    </div>
                                )}
                            </div>
                          ) : view === "file" ? (
                            <div
                                ref={filePreviewRef}
                                onContextMenu={handleFileSelectionMenu}
                                className={view === "file" && (!isMd || showSource) ? "flex-1 flex flex-col min-h-0 h-full overflow-hidden" : (isPdf || isImage || isVideo || isAudio) ? "flex-1 flex flex-col min-h-0 h-full" : ""}
                            >
                                {loadingFile ? (
                                    <div className="p-4 text-sm text-premium-text-tertiary">加载中...</div>
                                ) : !fileData || fileData.error ? (
                                    <div className="p-4 space-y-2 text-sm">
                                        <div className="font-medium text-red-500">{friendlyFileError(fileData?.error)}</div>
                                        {fileData?.matches && fileData.matches.length > 0 && (
                                            <div className="space-y-1.5">
                                                {fileData.matches.map((match) => (
                                                    <button
                                                        key={match}
                                                        type="button"
                                                        onClick={() => openFile(match, parentDir(match))}
                                                        className="block w-full rounded-lg border border-premium-border/60 bg-premium-bg-main px-3 py-2 text-left text-xs text-premium-text-secondary hover:bg-premium-bg-hover hover:text-premium-text-primary transition-colors"
                                                    >
                                                        <span className="block truncate font-medium text-premium-text-primary">
                                                            {basename(match)}
                                                        </span>
                                                        <span className="block break-all text-premium-text-tertiary">
                                                            {match}
                                                        </span>
                                                    </button>
                                                ))}
                                            </div>
                                        )}
                                        {filePath && (
                                            <div className="break-all text-xs text-premium-text-tertiary">
                                                查找路径：{filePath}
                                            </div>
                                        )}
                                        {fileData?.expanded_path && fileData.expanded_path !== filePath && (
                                            <div className="break-all text-xs text-premium-text-tertiary">
                                                展开路径：{fileData.expanded_path}
                                            </div>
                                        )}
                                        {fileData?.attempted_path && fileData.attempted_path !== filePath && fileData.attempted_path !== fileData.expanded_path && (
                                            <div className="break-all text-xs text-premium-text-tertiary">
                                                尝试路径：{fileData.attempted_path}
                                            </div>
                                        )}
                                        {fileData?.searched_path && fileData.searched_path !== filePath && (
                                            <div className="break-all text-xs text-premium-text-tertiary">
                                                搜索后缀：{fileData.searched_path}
                                            </div>
                                        )}
                                        {fileRoot && (
                                            <div className="break-all text-xs text-premium-text-tertiary">
                                                解析目录：{fileRoot}
                                            </div>
                                        )}
                                    </div>
                                ) : isPdf ? (
                                    <iframe
                                        title={basename(filePath)}
                                        src={`${rawUrl}#toolbar=0&navpanes=0&view=FitH`}
                                        className="w-full flex-1 min-h-0 border-0 bg-white"
                                    />
                                ) : isImage ? (
                                    <div className="p-4 flex items-center justify-center bg-premium-bg-main/30 min-h-[40vh]">
                                        <img
                                            src={rawUrl}
                                            alt={basename(filePath)}
                                            className="max-w-full max-h-[78vh] object-contain rounded-lg shadow-sm"
                                        />
                                    </div>
                                ) : isVideo ? (
                                    <div className="p-4 flex-1 flex flex-col items-center justify-center bg-premium-bg-main/30 min-h-[40vh] overflow-y-auto">
                                        <div className="w-full max-w-4xl flex flex-col items-center gap-3.5 my-auto">
                                            <div className="w-full relative rounded-xl overflow-hidden bg-black/90 shadow-lg border border-border/40 flex items-center justify-center">
                                                <video
                                                    key={rawUrl}
                                                    controls
                                                    playsInline
                                                    preload="metadata"
                                                    className="w-full max-h-[72vh] object-contain bg-black"
                                                    src={rawUrl}
                                                >
                                                    您的浏览器或客户端不支持直接播放该格式视频，请下载后播放。
                                                </video>
                                            </div>
                                            <div className="flex flex-wrap items-center justify-between w-full px-1 text-xs text-premium-text-tertiary gap-2">
                                                <div className="flex items-center gap-2">
                                                    <span className="font-medium text-premium-text-secondary truncate max-w-[260px] sm:max-w-[420px]">
                                                        {basename(filePath)}
                                                    </span>
                                                    {fileData?.size ? <span>({formatSize(fileData.size)})</span> : null}
                                                </div>
                                                <div className="flex items-center gap-2">
                                                    <button
                                                        type="button"
                                                        onClick={async () => {
                                                            try {
                                                                const res = await fetch(`/api/fs/open?path=${encodeURIComponent(filePath)}&root=${encodeURIComponent(fileRoot)}`);
                                                                const json = await res.json();
                                                                if (!json.success) {
                                                                    setFsToast({ message: json.error || "无法通过系统打开", type: "error" });
                                                                } else {
                                                                    setFsToast({ message: "已在系统默认程序中打开", type: "success" });
                                                                }
                                                            } catch (err: any) {
                                                                setFsToast({ message: err.message || "请求失败", type: "error" });
                                                            }
                                                        }}
                                                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-premium-bg-secondary hover:bg-premium-bg-hover text-premium-text-secondary hover:text-premium-text-primary transition-colors border border-border/40 text-xs"
                                                        title="用系统默认播放器打开"
                                                    >
                                                        <ExternalLink size={13} />
                                                        <span>系统打开</span>
                                                    </button>
                                                    <a
                                                        href={rawUrl}
                                                        download={basename(filePath)}
                                                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-premium-bg-secondary hover:bg-premium-bg-hover text-premium-text-secondary hover:text-premium-text-primary transition-colors border border-border/40 text-xs"
                                                        title="下载此视频"
                                                    >
                                                        <Download size={13} />
                                                        <span>下载</span>
                                                    </a>
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                ) : isAudio ? (
                                    <div className="p-8 flex-1 flex flex-col items-center justify-center bg-premium-bg-main/30 min-h-[30vh]">
                                        <div className="w-full max-w-md p-6 rounded-2xl bg-premium-bg-secondary/70 border border-border/50 shadow-md flex flex-col items-center gap-4">
                                            <div className="w-14 h-14 rounded-full bg-pink-500/10 flex items-center justify-center text-pink-500">
                                                <Music size={26} />
                                            </div>
                                            <div className="text-center">
                                                <div className="font-medium text-sm text-premium-text-primary truncate max-w-[280px]">
                                                    {basename(filePath)}
                                                </div>
                                                {fileData?.size ? (
                                                    <div className="text-xs text-premium-text-tertiary mt-0.5">
                                                        {formatSize(fileData.size)}
                                                    </div>
                                                ) : null}
                                            </div>
                                            <audio
                                                key={rawUrl}
                                                controls
                                                preload="metadata"
                                                className="w-full mt-2"
                                                src={rawUrl}
                                            >
                                                您的浏览器不支持音频播放。
                                            </audio>
                                            <div className="flex items-center gap-2 mt-2">
                                                <button
                                                    type="button"
                                                    onClick={async () => {
                                                        try {
                                                            const res = await fetch(`/api/fs/open?path=${encodeURIComponent(filePath)}&root=${encodeURIComponent(fileRoot)}`);
                                                            const json = await res.json();
                                                            if (!json.success) {
                                                                setFsToast({ message: json.error || "无法通过系统打开", type: "error" });
                                                            } else {
                                                                setFsToast({ message: "已在系统默认程序中打开", type: "success" });
                                                            }
                                                        } catch (err: any) {
                                                            setFsToast({ message: err.message || "请求失败", type: "error" });
                                                        }
                                                    }}
                                                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-premium-bg-main hover:bg-premium-bg-hover text-premium-text-secondary hover:text-premium-text-primary transition-colors border border-border/40 text-xs"
                                                >
                                                    <ExternalLink size={13} />
                                                    <span>系统打开</span>
                                                </button>
                                                <a
                                                    href={rawUrl}
                                                    download={basename(filePath)}
                                                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-premium-bg-main hover:bg-premium-bg-hover text-premium-text-secondary hover:text-premium-text-primary transition-colors border border-border/40 text-xs"
                                                >
                                                    <Download size={13} />
                                                    <span>下载</span>
                                                </a>
                                            </div>
                                        </div>
                                    </div>
                                ) : fileData.is_binary ? (
                                    <div className="p-4 text-sm text-premium-text-tertiary">二进制文件，无法预览（{formatSize(fileData.size || 0)}）</div>
                                ) : isHtml && !showSource ? (
                                    <iframe
                                        title={basename(filePath)}
                                        srcDoc={editContent}
                                        sandbox="allow-scripts allow-popups allow-forms"
                                        className="w-full h-[75vh] border-0 bg-white"
                                    />
                                ) : isMd && !showSource ? (
                                    <div className="p-4 prose prose-sm max-w-none break-words [--tw-prose-body:var(--color-foreground)] [--tw-prose-headings:var(--color-foreground)] [--tw-prose-bold:var(--color-foreground)] [--tw-prose-code:var(--color-foreground)] [--tw-prose-links:var(--color-primary)] [--tw-prose-quotes:var(--color-muted-foreground)] [--tw-prose-bullets:var(--color-muted-foreground)] [--tw-prose-counters:var(--color-muted-foreground)] [--tw-prose-hr:var(--color-border)] [--tw-prose-quote-borders:var(--color-border)] [--tw-prose-th-borders:var(--color-border)] [--tw-prose-td-borders:var(--color-border)] [--tw-prose-pre-bg:var(--color-muted)] [--tw-prose-pre-code:var(--color-foreground)]">
                                        <ReactMarkdown remarkPlugins={[remarkGfm]}>
                                            {editContent || ""}
                                        </ReactMarkdown>
                                        {fileData.truncated && (
                                            <p className="text-[11px] text-premium-text-tertiary">... (文件过大，已截断)</p>
                                        )}
                                    </div>
                                ) : (
                                    <div className="flex-1 flex flex-col min-h-0 h-full bg-background/50 overflow-hidden">
                                        <div className="flex-1 flex min-h-0 overflow-hidden">
                                            {/* 行号栏 */}
                                            <div
                                                ref={lineNumbersRef}
                                                className="select-none overflow-hidden py-4 pl-3 pr-2.5 text-right font-mono text-[12px] leading-[19.2px] text-muted-foreground/40 bg-muted/5 border-r border-premium-border/40 shrink-0"
                                                style={{ minWidth: "3.5em" }}
                                            >
                                                {Array.from({ length: editorLineCount }, (_, i) => (
                                                    <div key={i + 1} className="h-[19.2px] leading-[19.2px]">
                                                        {i + 1}
                                                    </div>
                                                ))}
                                            </div>

                                            {/* 源码编辑文本框 */}
                                            <textarea
                                                ref={textareaRef}
                                                value={editContent}
                                                onChange={(e) => handleContentChange(e.target.value)}
                                                onBlur={handleEditorBlur}
                                                onKeyDown={handleEditorKeyDown}
                                                onScroll={handleEditorScroll}
                                                spellCheck={false}
                                                autoCapitalize="off"
                                                autoComplete="off"
                                                autoCorrect="off"
                                                className="flex-1 w-full h-full resize-none bg-transparent p-4 font-mono text-[12px] leading-[19.2px] text-foreground outline-none whitespace-pre overflow-auto nice-scrollbar"
                                                placeholder="在此处输入源码..."
                                            />
                                        </div>

                                        {/* 底部吸底状态条 */}
                                        <div className="flex items-center justify-between px-4 py-2 border-t border-premium-border/40 bg-muted/10 text-[11px] text-muted-foreground select-none shrink-0 mt-auto">
                                            <div className="flex items-center gap-3">
                                                <span>{editorLineCount} 行</span>
                                                <span>{editContent.length} 字符</span>
                                                <span className="flex items-center gap-1.5 transition-colors">
                                                    {saveStatus === "saving" ? (
                                                        <>
                                                            <Loader2 size={12} className="animate-spin text-primary" />
                                                            <span className="text-primary">自动保存中...</span>
                                                        </>
                                                    ) : saveStatus === "unsaved" ? (
                                                        <>
                                                            <span className="size-1.5 rounded-full bg-amber-500 animate-pulse" />
                                                            <span className="text-amber-500">编辑中...</span>
                                                        </>
                                                    ) : (
                                                        <>
                                                            <span className="size-1.5 rounded-full bg-emerald-500" />
                                                            <span className="text-muted-foreground/70">已自动保存</span>
                                                        </>
                                                    )}
                                                </span>
                                                {fileData.truncated && (
                                                    <span className="text-red-400">文件过大已截断</span>
                                                )}
                                            </div>
                                            <div className="flex items-center gap-2 text-muted-foreground/60">
                                                <span>支持 ⌘Z 撤销</span>
                                            </div>
                                        </div>
                                    </div>
                                )}
                            </div>
                          ) : (
                            <>
                            {/* Member Search */}
                            <div className="px-4 pt-4 pb-2">
                                <div className="h-9 bg-premium-bg-secondary/45 rounded-md px-3 text-sm text-premium-text-tertiary flex items-center gap-2 border border-premium-border/60 focus-within:border-primary/35 focus-within:ring-2 focus-within:ring-primary/10 transition-[border-color,box-shadow]">
                                    <Search className="text-premium-text-tertiary flex-shrink-0" size={14} />
                                    <input
                                        type="text"
                                        placeholder="搜索群成员"
                                        value={memberQuery}
                                        onChange={(event) => setMemberQuery(event.target.value)}
                                        className="bg-transparent border-none outline-none w-full text-sm text-premium-text-primary placeholder:text-premium-text-tertiary"
                                    />
                                </div>
                            </div>

                            {/* Members Grid */}
                            <div className="bg-premium-bg-main px-4 py-4 grid grid-cols-4 gap-y-4 gap-x-2">
                                {/* 1. 人类好友成员 */}
                                {filteredSessionUsers.map((user) => (
                                    <div key={user.userId} className="flex flex-col items-center gap-1.5 group">
                                        <div className="size-[38px] rounded-lg overflow-hidden flex items-center justify-center bg-premium-bg-secondary/50 border border-primary/30 relative">
                                            <img
                                                src={user.avatar || getDefaultUserAvatar(user.userId)}
                                                alt={user.displayName || user.name || "好友"}
                                                className="w-full h-full object-cover block"
                                                onError={(e) => {
                                                    e.currentTarget.src = getDefaultUserAvatar(user.userId);
                                                }}
                                            />
                                        </div>
                                        <span className="text-[11px] text-premium-text-secondary truncate w-full text-center px-1 flex items-center justify-center gap-0.5">
                                            <span className="truncate">{user.displayName || user.name || "好友"}</span>
                                            {user.role === "owner" ? (
                                                <span className="text-[9px] px-1 rounded bg-amber-500/15 text-amber-500 shrink-0">群主</span>
                                            ) : (
                                                <span className="text-[9px] px-1 rounded bg-primary/15 text-primary shrink-0">好友</span>
                                            )}
                                        </span>
                                    </div>
                                ))}

                                {/* 2. AI 智能体成员 */}
                                {filteredSessionMembers.map((agent) => (
                                    <div
                                        key={agent.id}
                                        className="flex flex-col items-center gap-1.5 group"
                                        title={agent.displayName ? `${agent.displayName} (${agent.description})` : `${agent.name} (${agent.description})`}
                                    >
                                        <div className="size-[38px] rounded-lg overflow-hidden flex items-center justify-center bg-premium-bg-secondary/50 border border-premium-border/40">
                                            <AgentAvatar
                                                agentId={agent.id}
                                                agentType={agent.type}
                                                avatar={agent.avatar}
                                                name={agent.name}
                                                url={agent.metadata?.url}
                                                size={38}
                                                imageClassName="w-full h-full object-cover block"
                                                brandClassName="p-1.5"
                                                textClassName="w-full h-full flex items-center justify-center text-sm text-premium-text-tertiary font-medium"
                                            />
                                        </div>
                                        <span className="text-[11px] text-premium-text-secondary truncate w-full text-center px-1 flex items-center justify-center gap-0.5">
                                            <span className="truncate">{agent.displayName || agent.name}</span>
                                            {isCloudMode && (
                                                agent.type === "eden" ||
                                                agent.id?.toLowerCase().startsWith("eden@") ||
                                                agent.name?.toLowerCase() === "eden" ||
                                                supportsCloudMode
                                            ) && (
                                                <Cloud size={11} className="text-sky-400 shrink-0 fill-white drop-shadow-[0_1px_1px_rgba(0,0,0,0.1)]" title="云端模式" />
                                            )}
                                        </span>
                                    </div>
                                ))}

                                {/* Add Member Button */}
                                <button
                                    type="button"
                                    className="flex flex-col items-center gap-1.5 group cursor-pointer"
                                    onClick={openAddMember}
                                >
                                    <div className="size-[38px] rounded-lg border border-dashed border-premium-border/70 flex items-center justify-center text-premium-text-tertiary group-hover:border-primary/50 group-hover:text-primary transition-colors">
                                        <Plus size={16} />
                                    </div>
                                    <span className="text-[11px] text-premium-text-tertiary">添加</span>
                                </button>
                            </div>

                            <div className="mt-2 bg-premium-bg-main border-t border-premium-border/60">
                                <button
                                    type="button"
                                    onClick={openGroupNameDialog}
                                    className="w-full px-4 py-3 flex min-h-12 justify-between items-center text-left group cursor-pointer hover:bg-premium-bg-hover transition-colors"
                                >
                                    <span className="text-sm font-medium text-premium-text-primary">群聊名称</span>
                                    <div className="flex items-center gap-2 text-premium-text-tertiary">
                                        <span className="text-xs truncate max-w-[150px] text-premium-text-secondary flex items-center gap-1">
                                            <span className="truncate">{session.name}</span>
                                            {isCloudMode && (
                                                <Cloud size={12} className="text-sky-400 shrink-0 fill-white drop-shadow-[0_1px_1px_rgba(0,0,0,0.1)]" title="云端模式" />
                                            )}
                                        </span>
                                        <ChevronRight size={15} className="transition-transform group-hover:translate-x-0.5" />
                                    </div>
                                </button>
                                <button
                                    type="button"
                                    onClick={() => {
                                        setHistoryQuery("");
                                        setHistoryProjectFilter("all");
                                        setHistoryDeleteId(null);
                                        setShowHistoryDialog(true);
                                    }}
                                    className="w-full px-4 py-3 flex min-h-12 justify-between items-center text-left group cursor-pointer hover:bg-premium-bg-hover transition-colors"
                                >
                                    <span className="text-sm font-medium text-premium-text-primary">聊天记录</span>
                                    <div className="flex items-center gap-2 text-premium-text-tertiary">
                                        <span className="text-xs text-premium-text-secondary">{historicalSessions.length}</span>
                                        <ChevronRight
                                            size={15}
                                            className="transition-transform group-hover:translate-x-0.5"
                                        />
                                    </div>
                                </button>
                                <button
                                    type="button"
                                    onClick={openAnnouncementDialog}
                                    className="w-full px-4 py-3 flex flex-col gap-1.5 text-left group cursor-pointer hover:bg-premium-bg-hover transition-colors"
                                >
                                    <div className="flex justify-between items-center">
                                        <span className="text-sm font-medium text-premium-text-primary">群公告</span>
                                        <ChevronRight size={15} className="text-premium-text-tertiary group-hover:translate-x-0.5 transition-transform" />
                                    </div>
                                    <p className="text-xs text-premium-text-tertiary line-clamp-2 whitespace-pre-wrap">
                                        {currentAnnouncement || "未设置群公告"}
                                    </p>
                                </button>
                            </div>

                            {/* 模式切换：本地模式 ⇄ 云端模式（小圆角撑满整行，左右紧凑微边距） */}
                            {supportsCloudMode && (
                                <div className="mt-2 bg-premium-bg-main border-t border-premium-border/60 px-3 py-2.5">
                                    <div className="grid grid-cols-2 gap-2">
                                        <button
                                            type="button"
                                            onClick={() => handleToggleCloudMode(false)}
                                            className={`h-9 px-3 rounded-md text-xs font-medium transition-all flex items-center justify-center gap-1.5 cursor-pointer border ${
                                                !isCloudMode
                                                    ? "bg-primary text-primary-foreground border-primary shadow-xs font-semibold"
                                                    : "bg-premium-bg-secondary/40 text-premium-text-tertiary border-premium-border/50 hover:bg-premium-bg-hover hover:text-premium-text-primary"
                                            }`}
                                        >
                                            <Laptop size={14} className="shrink-0" />
                                            <span>本地模式</span>
                                        </button>
                                        <button
                                            type="button"
                                            onClick={() => handleToggleCloudMode(true)}
                                            title={isCloudMode ? "当前处于云端模式" : "切换至云端模式"}
                                            className={`h-9 px-3 rounded-md text-xs font-medium transition-all flex items-center justify-center gap-1.5 cursor-pointer border ${
                                                isCloudMode
                                                    ? "bg-primary text-primary-foreground border-primary shadow-xs font-semibold"
                                                    : "bg-premium-bg-secondary/40 text-premium-text-tertiary border-premium-border/50 hover:bg-premium-bg-hover hover:text-premium-text-primary"
                                            }`}
                                        >
                                            <Cloud size={14} className="shrink-0" />
                                            <span>云端模式</span>
                                        </button>
                                    </div>
                                </div>
                            )}

                            {/* Tab 内容联动：根据当前选中的模式展示特有配置，保持交互与视觉风格 100% 统一 */}
                            {isCloudMode ? (
                                /* 云端模式特有：云端工作目录（交互风格与本地工作目录完全统一） */
                                <div className="bg-premium-bg-main">
                                    <div className="px-4 py-3 flex min-h-12 justify-between items-center gap-3 group">
                                        <span className="text-sm font-medium text-premium-text-primary shrink-0">工作目录</span>
                                        <div className="flex items-center gap-1.5 text-premium-text-tertiary min-w-0">
                                            <button
                                                onClick={() => openTree(cloudWorkspaceDir, cloudWorkspaceDir)}
                                                title={cloudWorkspaceDir}
                                                className="flex items-center gap-1.5 min-w-0 cursor-pointer hover:opacity-80 transition-opacity"
                                            >
                                                <Folder size={15} className="shrink-0" />
                                                <span className="text-xs text-premium-text-secondary truncate max-w-[180px]">
                                                    Eden的云端工作空间
                                                </span>
                                                <ChevronRight size={15} className="shrink-0 group-hover:translate-x-0.5 transition-transform" />
                                            </button>
                                        </div>
                                    </div>
                                </div>
                            ) : (
                                /* 本地模式特有：本地工作目录与本地终端模式 */
                                <>
                                    <div className={`${supportsCloudMode ? "bg-premium-bg-main" : "mt-2 bg-premium-bg-main border-t border-premium-border/60"}`}>
                                        <div className="px-4 py-3 flex min-h-12 justify-between items-center gap-3 group">
                                            <span className="text-sm font-medium text-premium-text-primary shrink-0">工作目录</span>
                                            <div className="flex items-center gap-1.5 text-premium-text-tertiary min-w-0">
                                                {currentWorkingDir ? (
                                                    <>
                                                        <button
                                                            onClick={() => openTree(currentWorkingDir, currentWorkingDir)}
                                                            title={currentWorkingDir}
                                                            className="flex items-center gap-1.5 min-w-0 cursor-pointer hover:opacity-80 transition-opacity"
                                                        >
                                                            <Folder size={15} className="shrink-0" />
                                                            <span className="text-xs text-premium-text-secondary truncate max-w-[150px]">
                                                                {basename(currentWorkingDir)}
                                                            </span>
                                                            <ChevronRight size={15} className="shrink-0 group-hover:translate-x-0.5 transition-transform" />
                                                        </button>
                                                        <button
                                                            onClick={pickDir}
                                                            title="更换目录"
                                                            aria-label="更换工作目录"
                                                            className="h-7 w-7 inline-flex items-center justify-center rounded-md hover:bg-premium-bg-hover hover:text-premium-text-primary transition-colors"
                                                        >
                                                            <FolderOpen size={15} />
                                                        </button>
                                                        <button
                                                            onClick={clearWorkingDir}
                                                            title="清空目录"
                                                            aria-label="清空工作目录"
                                                            className="h-7 w-7 inline-flex items-center justify-center rounded-md hover:bg-red-50 hover:text-red-500 transition-colors"
                                                        >
                                                            <Trash2 size={14} />
                                                        </button>
                                                    </>
                                                ) : (
                                                    <button
                                                        onClick={pickDir}
                                                        className="flex items-center gap-1.5 cursor-pointer hover:opacity-80 transition-opacity"
                                                    >
                                                        <FolderOpen size={15} />
                                                        <span className="text-xs">选择文件夹</span>
                                                        <ChevronRight size={15} />
                                                    </button>
                                                )}
                                            </div>
                                        </div>
                                    </div>

                                    {/* 终端模式（本地模式特有）：会话有唯一 CLI agent 时直接操作其原生 TUI */}
                                    {effectiveSupportsTerminal && (
                                        <div className="bg-premium-bg-main border-t border-premium-border/60">
                                            <div className="px-4 py-3 flex min-h-12 justify-between items-center">
                                                <div className="min-w-0 pr-4">
                                                    <span className="text-sm font-medium text-premium-text-primary">
                                                        终端模式
                                                    </span>
                                                </div>
                                                <Switch
                                                    checked={!!terminalMode}
                                                    onCheckedChange={(val: boolean) => onToggleTerminalMode?.(val)}
                                                />
                                            </div>
                                        </div>
                                    )}
                                </>
                            )}

                            {isDeepSeekHarnessSession && (
                                <div className="mt-2 bg-premium-bg-main border-t border-premium-border/60">
                                    <div className="px-4 py-3 flex min-h-12 justify-between items-center">
                                        <span className="text-sm font-medium text-premium-text-primary">Web UI</span>
                                        <div className="flex items-center gap-2">
                                            {isHarnessWebUiEnabled && (
                                                <button
                                                    type="button"
                                                    title="在浏览器中打开"
                                                    onClick={async () => {
                                                        const res = await harnessProfilesAPI.getWebUiStatus();
                                                        if (res?.url) {
                                                            window.open(res.url, "_blank");
                                                        } else {
                                                            window.open("http://127.0.0.1:3080", "_blank");
                                                        }
                                                    }}
                                                    className="p-1.5 rounded-md text-premium-text-tertiary hover:text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
                                                >
                                                    <ExternalLink size={14} />
                                                </button>
                                            )}
                                            {webUiToggling && <Loader2 className="w-3.5 h-3.5 animate-spin text-blue-500" />}
                                            <Switch
                                                checked={isHarnessWebUiEnabled}
                                                disabled={webUiToggling}
                                                onCheckedChange={handleToggleHarnessWebUi}
                                            />
                                        </div>
                                    </div>
                                </div>
                            )}

                            {isPiCodingSession && (
                                <div className="mt-2 bg-premium-bg-main border-t border-premium-border/60">
                                    <button
                                        type="button"
                                        onClick={() => setShowPiPluginWorkspace(true)}
                                        className="w-full px-4 py-3 flex min-h-12 justify-between items-center text-left group cursor-pointer hover:bg-premium-bg-hover transition-colors"
                                    >
                                        <span className="text-sm font-medium text-premium-text-primary">pi扩展生态</span>
                                        <div className="flex items-center gap-2 text-premium-text-tertiary">
                                            <ChevronRight size={15} />
                                        </div>
                                    </button>
                                </div>
                            )}

            {showPiPluginWorkspace && (
                <PiPluginWorkspace onClose={() => setShowPiPluginWorkspace(false)} />
            )}

            {/* 插件配置 (按聊天室隔离，默认折叠，默认都不展示) */}
            <div className="mt-2 bg-premium-bg-main border-t border-premium-border/60">
                <button
                    type="button"
                    onClick={() => setShowExtensionsOptions((prev) => !prev)}
                    aria-expanded={showExtensionsOptions}
                    className="w-full px-4 py-3 flex min-h-12 justify-between items-center text-left group cursor-pointer hover:bg-premium-bg-hover transition-colors"
                >
                    <span className="text-sm font-medium text-premium-text-primary">插件</span>
                    <div className="flex items-center gap-2 text-premium-text-tertiary">
                        <span className="text-xs text-premium-text-secondary">
                            {enabledExtensionsCount > 0 ? `已启用 ${enabledExtensionsCount} 个` : "未开启"}
                        </span>
                        <ChevronDown
                            size={15}
                            className={`transition-transform duration-200 ${
                                showExtensionsOptions ? "rotate-180" : ""
                            }`}
                        />
                    </div>
                </button>
                <AnimatePresence initial={false}>
                    {showExtensionsOptions && (
                        <motion.div
                            initial={{ opacity: 0, height: 0 }}
                            animate={{ opacity: 1, height: "auto" }}
                            exit={{ opacity: 0, height: 0 }}
                            transition={{ duration: 0.2, ease: "easeInOut" }}
                            className="overflow-hidden"
                        >
                            <div className="px-4 pb-3 pt-1 space-y-2">
                                <p className="text-[11px] text-premium-text-tertiary mb-2">
                                    开启后将在当前聊天室右侧贴边展示插件把手，支持人机活文档与工具协同。
                                </p>
                                {extensions
                                    .filter((ext) => ext.enabled)
                                    .map((ext) => {
                                        const isChecked = !!sessionExtensionMap[ext.id];
                                        return (
                                            <div
                                                key={ext.id}
                                                className="flex items-center justify-between p-2.5 rounded-lg border border-premium-border/50 bg-premium-bg-secondary/40 hover:bg-premium-bg-hover/70 transition-colors"
                                            >
                                                <div className="min-w-0 pr-3">
                                                    <div className="flex items-center gap-1.5">
                                                        <span className="text-xs font-semibold text-premium-text-primary truncate">
                                                            {ext.name}
                                                        </span>
                                                        {ext.isBuiltin && (
                                                            <span className="text-[10px] px-1 py-0.2 rounded bg-primary/10 text-primary font-medium">
                                                                内置
                                                            </span>
                                                        )}
                                                    </div>
                                                    {ext.description && (
                                                        <p className="text-[11px] text-premium-text-tertiary truncate max-w-[220px] mt-0.5">
                                                            {ext.description}
                                                        </p>
                                                    )}
                                                </div>
                                                <Switch
                                                    checked={isChecked}
                                                    className="scale-75 origin-right shrink-0"
                                                    onCheckedChange={(checked) => {
                                                        setSessionExtensionVisible(roomScopeKey, ext.id, checked, sessionId);
                                                        if (!checked && activeExtensionId === ext.id) {
                                                            closeSidecar();
                                                        }
                                                        setTimeout(() => {
                                                            const nextVisibility = useExtensionStore.getState().sessionExtensionVisibility;
                                                            const nextMap = resolveRoomExtensionMap(nextVisibility, session, sessionId);
                                                            const mountedIds = extensions
                                                                .filter((e) => e.enabled && !!nextMap[e.id])
                                                                .map((e) => e.id);
                                                            wsClient.send({
                                                                type: "update_session",
                                                                data: {
                                                                    sessionId,
                                                                    updates: {
                                                                        mountedExtensions: mountedIds,
                                                                    },
                                                                },
                                                            });
                                                        }, 0);
                                                    }}
                                                />
                                            </div>
                                        );
                                    })}
                            </div>
                        </motion.div>
                    )}
                </AnimatePresence>
            </div>

            {/* 聊天背景 */}
                           <div className="mt-2 bg-premium-bg-main border-t border-premium-border/60">
                               <button
                                   type="button"
                                   onClick={() => setShowBackgroundDialog(true)}
                                   className="w-full px-4 py-3 flex min-h-12 justify-between items-center text-left group cursor-pointer hover:bg-premium-bg-hover transition-colors"
                               >
                                   <span className="text-sm font-medium text-premium-text-primary">聊天背景</span>
                                   <div className="flex items-center gap-2 text-premium-text-tertiary">
                                       {currentBackgroundUrl ? (
                                           <img
                                               src={currentBackgroundUrl}
                                               alt=""
                                               className="w-6 h-6 rounded object-cover border border-premium-border/40"
                                           />
                                       ) : (
                                           <span className="text-xs text-premium-text-secondary">默认</span>
                                       )}
                                       <ChevronRight size={15} />
                                   </div>
                               </button>
                           </div>



                            {session.type === "direct" && isDesktopViewport && (
                                <div className="mt-2 bg-premium-bg-main border-t border-premium-border/60">
                                    <button
                                        type="button"
                                        onClick={() => setShowSessionSwitchOptions((prev) => !prev)}
                                        aria-expanded={showSessionSwitchOptions}
                                        className="w-full px-4 py-3 flex min-h-12 justify-between items-center text-left group cursor-pointer hover:bg-premium-bg-hover transition-colors"
                                    >
                                        <span className="text-sm font-medium text-premium-text-primary">会话切换方式</span>
                                        <div className="flex items-center gap-2 text-premium-text-tertiary">
                                            <span className="text-xs text-premium-text-secondary">
                                                {directChatSessionDisplay === "tabs" ? "标签页模式" : "聚焦模式"}
                                            </span>
                                            <ChevronDown
                                                size={15}
                                                className={`transition-transform duration-200 ${
                                                    showSessionSwitchOptions ? "rotate-180" : ""
                                                }`}
                                            />
                                        </div>
                                    </button>
                                    <AnimatePresence initial={false}>
                                        {showSessionSwitchOptions && (
                                            <motion.div
                                                initial={{ opacity: 0, height: 0 }}
                                                animate={{ opacity: 1, height: "auto" }}
                                                exit={{ opacity: 0, height: 0 }}
                                                transition={{ duration: 0.2, ease: "easeInOut" }}
                                                className="overflow-hidden"
                                            >
                                                <div className="px-4 pb-3 pt-1">
                                                    <div role="group" aria-label="会话切换方式" className="grid grid-cols-2 gap-2">
                                                        <button
                                                            type="button"
                                                            onClick={() => setDirectChatSessionDisplayForAgent(session.agentId, "quick")}
                                                            aria-pressed={directChatSessionDisplay === "quick"}
                                                            className={`min-w-0 rounded-md border px-2.5 py-2 text-left transition-colors cursor-pointer ${
                                                                directChatSessionDisplay === "quick"
                                                                    ? "border-primary/45 bg-primary/5 text-premium-text-primary shadow-sm"
                                                                    : "border-premium-border/60 text-premium-text-secondary hover:border-premium-border hover:bg-premium-bg-hover"
                                                            }`}
                                                        >
                                                            <span className="flex items-center gap-1.5 text-xs font-medium">
                                                                <PlusIcon size={15} />
                                                                聚焦模式
                                                            </span>
                                                            <span className="mt-1 block truncate text-[11px] text-premium-text-tertiary">
                                                                通过 + 新建会话
                                                            </span>
                                                        </button>
                                                        <button
                                                            type="button"
                                                            onClick={() => setDirectChatSessionDisplayForAgent(session.agentId, "tabs")}
                                                            aria-pressed={directChatSessionDisplay === "tabs"}
                                                            className={`min-w-0 rounded-md border px-2.5 py-2 text-left transition-colors cursor-pointer ${
                                                                directChatSessionDisplay === "tabs"
                                                                    ? "border-primary/45 bg-primary/5 text-premium-text-primary shadow-sm"
                                                                    : "border-premium-border/60 text-premium-text-secondary hover:border-premium-border hover:bg-premium-bg-hover"
                                                            }`}
                                                        >
                                                            <span className="flex items-center gap-1.5 text-xs font-medium">
                                                                <PanelsTopLeft size={15} />
                                                                标签页模式
                                                            </span>
                                                            <span className="mt-1 block truncate text-[11px] text-premium-text-tertiary">
                                                                顶部切换会话
                                                            </span>
                                                        </button>
                                                    </div>
                                                </div>
                                            </motion.div>
                                        )}
                                    </AnimatePresence>
                                </div>
                            )}

                            {/* Danger Zone */}
                            <div className="mt-5 border-t border-premium-border/60 px-4 py-4 space-y-2">
                                <Button
                                    variant="ghost"
                                    className="w-full h-9 rounded-md text-destructive hover:bg-destructive/10 hover:text-destructive font-medium gap-2"
                                    onClick={async () => {
                                        if (!confirm("确定要退出群聊吗？")) return;
                                        if (isCloudGroup) {
                                            try {
                                                await groupsAPI.leaveGroup(sessionId);
                                            } catch (err: any) {
                                                alert(err?.message || "退出群聊失败，请稍后重试");
                                                return;
                                            }
                                        }
                                        useEdenStore.getState().deleteSession(sessionId);
                                        onClose();
                                    }}
                                >
                                    <Trash2 size={15} />
                                    退出并删除
                                </Button>
                                {isCloudGroup && Boolean((session?.metadata as any)?.isOwner) && (
                                    <Button
                                        variant="ghost"
                                        className="w-full h-9 rounded-md text-destructive/85 hover:bg-destructive/15 hover:text-destructive font-medium gap-2"
                                        onClick={async () => {
                                            if (!confirm("确定要解散该群聊吗？解散后所有成员的群记录将被清除，且不可恢复。")) return;
                                            try {
                                                await groupsAPI.deleteGroup(sessionId);
                                            } catch (err: any) {
                                                alert(err?.message || "解散群聊失败，请稍后重试");
                                                return;
                                            }
                                            useEdenStore.getState().deleteSession(sessionId);
                                            onClose();
                                        }}
                                    >
                                        <Trash2 size={15} />
                                        解散群聊
                                    </Button>
                                )}
                            </div>
                            </>
                          )}
                        </div>

                        {selectionMenu && (
                            <div
                                className="fixed inset-0 z-[100]"
                                onMouseDown={() => setSelectionMenu(null)}
                                onContextMenu={(event) => {
                                    event.preventDefault();
                                    setSelectionMenu(null);
                                }}
                            >
                                <div
                                    role="menu"
                                    aria-label="文件选区操作"
                                    className="absolute w-44 overflow-hidden rounded-lg border border-premium-border/80 bg-popover/95 py-1.5 shadow-2xl backdrop-blur-xl animate-in fade-in zoom-in-95 duration-100"
                                    style={{ left: selectionMenu.x, top: selectionMenu.y }}
                                    onMouseDown={(event) => event.stopPropagation()}
                                >
                                    <button
                                        type="button"
                                        role="menuitem"
                                        onClick={() => {
                                            onFavoriteFileSelection?.(selectionMenu);
                                            setSelectionMenu(null);
                                        }}
                                        className="flex w-full items-center gap-3 px-3.5 py-2 text-sm text-premium-text-primary transition-colors hover:bg-premium-bg-hover focus-visible:outline-none focus-visible:bg-premium-bg-hover"
                                    >
                                        <Star size={16} className="text-premium-text-secondary" />
                                        收藏
                                    </button>
                                    <button
                                        type="button"
                                        role="menuitem"
                                        onClick={copyFileSelection}
                                        className="flex w-full items-center gap-3 px-3.5 py-2 text-sm text-premium-text-primary transition-colors hover:bg-premium-bg-hover focus-visible:outline-none focus-visible:bg-premium-bg-hover"
                                    >
                                        <Copy size={16} className="text-premium-text-secondary" />
                                        复制
                                    </button>
                                    <button
                                        type="button"
                                        role="menuitem"
                                        onClick={() => {
                                            onQuoteFileSelection?.(selectionMenu);
                                            setSelectionMenu(null);
                                        }}
                                        className="flex w-full items-center gap-3 px-3.5 py-2 text-sm text-premium-text-primary transition-colors hover:bg-premium-bg-hover focus-visible:outline-none focus-visible:bg-premium-bg-hover"
                                    >
                                        <Quote size={16} className="text-premium-text-secondary" />
                                        引用
                                    </button>
                                </div>
                            </div>
                        )}
            </DockedPanel>

            <SessionAddMemberModal
                open={isOpen && showAddMember}
                onClose={() => setShowAddMember(false)}
                pendingMemberIds={pendingMemberIds}
                togglePendingMember={togglePendingMember}
                addMemberQuery={addMemberQuery}
                setAddMemberQuery={setAddMemberQuery}
                filteredAddableAgents={filteredAddableAgents}
                addableAgents={addableAgents}
                handleAddMembers={handleAddMembers}
            />

            <SessionChatDialogs
                session={session}
                showBackgroundDialog={isOpen && showBackgroundDialog}
                setShowBackgroundDialog={setShowBackgroundDialog}
                currentBackgroundUrl={currentBackgroundUrl}
                handleChatBgFileChange={handleChatBgFileChange}
                handleSelectPresetBackground={handleSelectPresetBackground}
                handleClearChatBackground={handleClearChatBackground}
                showGroupNameDialog={isOpen && showGroupNameDialog}
                setShowGroupNameDialog={setShowGroupNameDialog}
                groupName={groupName}
                setGroupName={setGroupName}
                handleSaveGroupName={handleSaveGroupName}
                showAnnouncementDialog={isOpen && showAnnouncementDialog}
                setShowAnnouncementDialog={setShowAnnouncementDialog}
                announcementText={announcementText}
                setAnnouncementText={setAnnouncementText}
                currentAnnouncement={currentAnnouncement}
                handleSaveAnnouncement={handleSaveAnnouncement}
            />

            <SessionHistoryDialog
                open={isOpen && showHistoryDialog}
                onOpenChange={setShowHistoryDialog}
                historicalSessions={historicalSessions}
                filteredHistoricalSessions={filteredHistoricalSessions}
                filteredHistoryProjectGroups={filteredHistoryProjectGroups}
                historyQuery={historyQuery}
                setHistoryQuery={setHistoryQuery}
                historyProjectFilters={historyProjectFilters}
                historyProjectFilter={historyProjectFilter}
                setHistoryProjectFilter={setHistoryProjectFilter}
                historyDeleteId={historyDeleteId}
                setHistoryDeleteId={setHistoryDeleteId}
                historyDeletingId={historyDeletingId}
                historyTitleFor={historyTitleFor}
                historyDateFor={historyDateFor}
                normalizeHistoryTitle={normalizeHistoryTitle}
                handleHistoryDelete={handleHistoryDelete}
                onSelectSession={(targetSessionId) => {
                    setActiveSessionId(targetSessionId);
                    setShowHistoryDialog(false);
                    onClose();
                }}
            />

            <SessionFsDialogs
                treeContextMenu={treeContextMenu}
                treeContextMenuRef={treeContextMenuRef}
                setTreeContextMenu={setTreeContextMenu}
                handleCopyEntryPath={handleCopyEntryPath}
                openRenameDialog={openRenameDialog}
                openCreateDialog={openCreateDialog}
                openDeleteDialog={openDeleteDialog}
                refreshDirectory={refreshDirectory}
                fsToast={fsToast}
                fsCreateDialog={fsCreateDialog}
                setFsCreateDialog={setFsCreateDialog}
                handleCreateSubmit={handleCreateSubmit}
                fsRenameDialog={fsRenameDialog}
                setFsRenameDialog={setFsRenameDialog}
                handleRenameSubmit={handleRenameSubmit}
                fsDeleteDialog={fsDeleteDialog}
                setFsDeleteDialog={setFsDeleteDialog}
                handleDeleteSubmit={handleDeleteSubmit}
                basename={basename}
            />
        </>
    );
}

function Plus({ size, className }: { size?: number; className?: string }) {
    return (
        <svg
            width={size || 24}
            height={size || 24}
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            className={className}
        >
            <line x1="12" y1="5" x2="12" y2="19"></line>
            <line x1="5" y1="12" x2="19" y2="12"></line>
        </svg>
    );
}
