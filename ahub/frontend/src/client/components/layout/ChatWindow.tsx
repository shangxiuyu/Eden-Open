import React, { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { MoreVertical, Paperclip, Plus, Check, Star, Copy, CheckCheck, Quote, Trash2, X, Send, Newspaper, PackageOpen, Search, LoaderCircle, ChevronDown, FolderOpen, Wallet, Coins, ArrowRight, Cloud, Globe, GitBranch, Workflow, ClipboardList, ShieldCheck, Zap, RotateCw, ExternalLink } from "lucide-react";
import { useEdenStore } from "~/store/useEdenStore";
import { wsClient } from "~/utils/WebSocketClient";
import { webSocketService } from "@/services/WebSocketService";
import { isSilenceMarker } from "~/utils/silenceMarker";
import { MessageContent, LiveThinkingPhrase } from "../common/MessageContent";
import { TokenExhaustedCard, isTokenExhaustedMessage } from "../chat/TokenExhaustedCard";
import { useSmoothStreamBuffer } from "../common/IncrementalMarkdownView";
import { ChatInputSuite } from "./ChatInputSuite";
import type { InlineTextEntity } from "../common/MarkdownView";
import { FavoritePicker, FavoriteCard } from "../common/FavoritePicker";
import { ForwardPicker } from "../common/ForwardPicker";
import { SessionRecordPicker } from "../common/SessionRecordPicker";
import { RedPacketComposer, RedPacketCard, type RedPacketInfo } from "../common/RedPacketComposer";
import { getSessionProjectPath, groupSessionsByProject } from "../common/SessionRecordPicker";
import type { AgentDefinition, FavoriteItem, FavoriteRef, Message, Session, ShareRef, UploadedFile } from "@shared/types";
import { LinkSidebar, type WebSelectionPayload } from "../features/LinkSidebar";
import {
  getPreferredSessionDetailsDisplayMode,
  setPreferredSessionDetailsDisplayMode,
  type FileSelectionPayload,
  type SessionDetailsDisplayMode,
} from "./sessionDetailsPreferences";
import type { SessionDetailsProps } from "./SessionDetails";
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { AgentProfileCardModal } from "../modals/AgentProfileCardModal";
import { MODAL_LAYER_CLASS, ModalPortal } from "@/components/ui/ModalPortal";
import { UnreadCountBadge } from "@/components/ui/UnreadCountBadge";
import { MobileBackButton } from "@/components/common/MobileBackButton";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import { UserAvatar } from "@/components/common/UserAvatar";
import { useAuthStore } from "@/store/authStore";
import { LifestyleAgentSwitcher } from "../chat/LifestyleAgentSwitcher";
import { isLifestyleSession } from "~/utils/lifestyleHub";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import { NativeWebHost, USE_NATIVE_VIEW, hasNativeViewApi, webAgentPartitionForUrl } from "../common/NativeWebHost";
import { RightWorkspacePanel, type RightWorkspaceTabItem } from "../common/RightWorkspacePanel";
import { DockedPanel } from "../common/DockedPanel";
import { miniProgramIconSrc } from "~/utils/miniProgramIcons";
import {
  KNOWN_MINI_PROGRAM_TEXT_ALIASES,
  fetchMiniProgramCatalog,
  miniProgramIdOf,
  miniProgramTextLabels,
  type MiniProgramCatalogItem,
} from "~/utils/miniProgramCatalog";
import { FAVORITES_CONTACT_ID, isFavoritesContactSession } from "~/constants/favoritesContact";
import { DEFAULT_USER_AVATAR, getDefaultUserAvatar, resolveUserAvatarUrl } from "~/constants/userAvatar";
import { useUiSettingsStore } from "~/store/uiSettingsStore";
import { getChatBackgroundUrl } from "~/utils/chatBackgrounds";
import { clearChatDraft } from "~/utils/chatDrafts";
import { findBlankSession, hasSameSessionScope } from "~/utils/sessionCreation";
import {
  attachmentResourceUrl,
  getMessageAttachments,
  isImageAttachment,
  readFileAsAttachment,
} from "~/utils/chatAttachments";
import {
  HarnessConversationSurface,
  HARNESS_CONVERSATION_SURFACE_PLUGIN_ID,
} from "./HarnessConversationSurface";
import { ChatExtensionRail } from "../extensions/ChatExtensionRail";
import { ChatExtensionSidecar } from "../extensions/ChatExtensionSidecar";
import { useExtensionStore } from "../../store/extensionStore";
import { useMemoStore } from "../../store/memoStore";
import { getRoomScopeKey, resolveRoomExtensionMap, isTaskRelatedSession, isSystemPlaceholderMemo } from "~/utils/roomExtensionScope";
import { groupsAPI } from "@/services/api/groups";
import { resolveAgentOwnership } from "~/utils/agentOwnership";
import {
  containsExactMention,
  getTargetLocalAgentsForGroupMessage,
  forwardedGroupMsgIds,
  recordForwardedGroupMsgId,
} from "~/utils/groupAgentDispatcher";
import { hasVisibleStreamingMessageContent } from "./chat/ChatWindowParts";

const MESSAGE_WINDOW_INITIAL = 80;
const MESSAGE_WINDOW_STEP = 60;
const MESSAGE_WINDOW_THRESHOLD = 120;
const EMPTY_MESSAGES: any[] = [];
const DETAILS_PANEL_WIDTH_KEY = "chatDetailsSplitWidth";
const DETAILS_PANEL_MIN_WIDTH = 300;
const DETAILS_PANEL_FALLBACK_WIDTH = 420;
const DEFAULT_SESSION_TAB_TITLE = "新对话";
const SESSION_TAB_TITLE_MAX_LENGTH = 32;
const SESSION_TAB_FALLBACK_COUNT = 4;
const UNASSIGNED_PROJECT_ID = "__unassigned_project__";
const SessionTabsDropdownContent = DropdownMenuContent as React.ComponentType<
  React.PropsWithChildren<{
    align?: "start" | "center" | "end";
    sideOffset?: number;
    avoidCollisions?: boolean;
    className?: string;
    style?: React.CSSProperties;
  }>
>;
const FileExplorerView = React.lazy<React.ComponentType<{ files: File[] }>>(() =>
  import("../features/FileExplorerView").then((module) => ({
    default: module.FileExplorerView,
  }))
);
const SessionDetails = React.lazy<React.ComponentType<SessionDetailsProps>>(() =>
  import("./SessionDetails").then((module) => ({ default: module.SessionDetails }))
);
const PtyTerminal = React.lazy<React.ComponentType<{
  sessionId: string;
  agentName?: string;
  darkOnly?: boolean;
}>>(() => import("../features/PtyTerminal").then((module) => ({ default: module.PtyTerminal })));
import { MiniProgramWorkspace } from "../features/MiniProgramWorkspace";
const DEBUG_AHUB_FRONTEND = import.meta.env.DEV && localStorage.getItem("ahub_debug_frontend") === "1";
const debugLog = (...args: any[]) => {
  if (DEBUG_AHUB_FRONTEND) console.log(...args);
};
import {
  splitContentIntoParagraphs,
  isProtectedUploadUrl,
  ProtectedAttachmentLink,
  IMAGE_MIME_EXTENSIONS,
  IMAGE_NAME_RE,
  imageExtensionForMime,
  isClipboardImageItem,
  nameClipboardImage,
  compactSessionTabTitle,
  sessionTabTitle,
  type SharePickerTab,
  makeArticleShare,
  makeMiniProgramShare,
  ShareCard,
  SharePicker,
  MessageHistorySkeleton,
  MESSAGE_TIME_SEPARATOR_GAP_MS,
  formatClock,
  isSameLocalDate,
  formatMessageTimeSeparator,
  type ChatMessageItemProps,
  ChatMessageItem,
} from "./chat/ChatWindowParts";
import { ChatWindowTopBar } from "./chat/ChatWindowTopBar";
import { WebAgentSurface } from "./chat/WebAgentSurface";
import { ChatWindowOverlays } from "./chat/ChatWindowOverlays";
export { ShareCard };

/**
 * ChatWindow - 聊天窗口
 *
 * 显示消息历史和输入框
 */
export function ChatWindow({ sessionId, detailsSplitOpen = false, onDetailsSplitOpenChange, compact = false }: ChatWindowProps) {
  const navigate = useNavigate();
  const { user } = useAuthStore();
  const setChatDetailsOverlayOpen = useEdenStore((state) => state.setChatDetailsOverlayOpen);
  const userDisplayName = user?.displayName || user?.nickname || user?.username || user?.email?.split("@")[0] || "我";
  const userAvatar = resolveUserAvatarUrl(user?.avatar) || getDefaultUserAvatar(user?.id || user?.email);

  const [editingSessionTabId, setEditingSessionTabId] = useState<string | null>(null);
  const [editingSessionTabTitle, setEditingSessionTabTitle] = useState("");
  const [overflowProjectFilterId, setOverflowProjectFilterId] = useState("all");
  const [activeTab, setActiveTab] = useState<"chat" | "files">("chat");
  const [allAgents, setAllAgents] = useState<AgentDefinition[]>([]);
  // const [showFileSidebar, setShowFileSidebar] = useState(false); // Removed sidebar state
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const sessionFileSplit = useUiSettingsStore((state) => state.sessionFileSplit[sessionId]);
  const setSessionFileSplit = useUiSettingsStore((state) => state.setSessionFileSplit);
  const [localShowDetails, _setShowDetails] = useState(() => Boolean(sessionFileSplit?.isOpen));
  const showDetails = localShowDetails;
  const [detailsDrawerOpen, setDetailsDrawerOpen] = useState(false);
  const chatRootRef = useRef<HTMLDivElement>(null);
  const [isCompressedView, setIsCompressedView] = useState(false);
  const chatColumnObserverRef = useRef<ResizeObserver | null>(null);

  const chatColumnRef = React.useCallback((node: HTMLDivElement | null) => {
    if (chatColumnObserverRef.current) {
      chatColumnObserverRef.current.disconnect();
      chatColumnObserverRef.current = null;
    }
    if (node) {
      const update = () => {
        const width = node.getBoundingClientRect().width;
        // 当聊天内容栏宽度小于 720px（如右侧黑板/插件开启，或 PC 窗口收窄时）判定为紧凑展开模式
        setIsCompressedView(width > 0 && width < 720);
      };
      update();
      const ro = new ResizeObserver(update);
      ro.observe(node);
      chatColumnObserverRef.current = ro;
    }
  }, []);

  useEffect(() => {
    return () => {
      chatColumnObserverRef.current?.disconnect();
    };
  }, []);
  const sessionTabsHeaderRef = useRef<HTMLDivElement>(null);
  const sessionTabViewportRef = useRef<HTMLDivElement>(null);
  const overflowTabsTriggerRef = useRef<HTMLButtonElement>(null);
  const [overflowMenuGeometry, setOverflowMenuGeometry] = useState({ width: 0, rightOffset: 0 });
  const [sessionTabViewportWidth, setSessionTabViewportWidth] = useState(0);
  const [chatContentLeft, setChatContentLeft] = useState(0);
  const updateOverflowMenuGeometry = React.useCallback(() => {
    const headerRect = sessionTabsHeaderRef.current?.getBoundingClientRect();
    const triggerRect = overflowTabsTriggerRef.current?.getBoundingClientRect();
    if (!headerRect || !triggerRect) return;
    setOverflowMenuGeometry({
      width: Math.round(headerRect.width),
      rightOffset: Math.round(headerRect.right - triggerRect.right),
    });
  }, []);
  const storedDetailsPanelWidth = useUiSettingsStore((state) => state.detailsPanelWidth);
  const setStoredDetailsPanelWidth = useUiSettingsStore((state) => state.setDetailsPanelWidth);

  const clampDetailsPanelWidth = (width: number) => {
    if (typeof window === "undefined") return width;
    const maxWidth = Math.max(
      DETAILS_PANEL_MIN_WIDTH,
      Math.min(Math.round(window.innerWidth * 0.7), window.innerWidth - 64 - 68 - 380)
    );
    return Math.min(Math.max(width, DETAILS_PANEL_MIN_WIDTH), maxWidth);
  };
  const [detailsAsSplit, setDetailsAsSplit] = useState(() =>
    typeof window === "undefined" ? true : window.matchMedia("(min-width: 768px)").matches
  );
  const [isDesktopViewport, setIsDesktopViewport] = useState(() =>
    typeof window === "undefined" ? true : window.matchMedia("(min-width: 768px)").matches
  );
  const [detailsPanelWidth, setDetailsPanelWidth] = useState(() => {
    if (typeof window === "undefined") return DETAILS_PANEL_FALLBACK_WIDTH;
    const saved = storedDetailsPanelWidth || Number(localStorage.getItem(DETAILS_PANEL_WIDTH_KEY));
    return clampDetailsPanelWidth(
      Number.isFinite(saved) && saved >= DETAILS_PANEL_MIN_WIDTH
        ? saved
        : DETAILS_PANEL_FALLBACK_WIDTH
    );
  });
  const detailsPanelWidthRef = useRef(detailsPanelWidth);
  const [isDetailsResizing, setIsDetailsResizing] = useState(false);
  const setShowDetails = (val: boolean) => {
    debugLog("[ChatWindow] setShowDetails called with:", val);
    _setShowDetails(val);
    if (!val) {
      onDetailsSplitOpenChange?.(false);
      setSessionFileSplit(sessionId, null);
      return;
    }
    // 桌面端打开文件直接开启右侧并排分栏展示
    onDetailsSplitOpenChange?.(!compact);
  };
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  // 聊天中点击文件 / 小程序 → 在工作区打开（nonce 用于重复点击同一项目也能触发）
  const [fileRequest, setFileRequest] = useState<{
    path: string;
    root?: string;
    nonce: number;
    type?: "file" | "miniProgram";
    appId?: string;
    title?: string;
  }>(() => ({
    path: sessionFileSplit?.isOpen ? sessionFileSplit.path : "",
    root: sessionFileSplit?.isOpen ? sessionFileSplit.root : undefined,
    type: sessionFileSplit?.isOpen ? sessionFileSplit.type : "file",
    appId: sessionFileSplit?.isOpen ? sessionFileSplit.appId : undefined,
    title: sessionFileSplit?.isOpen ? sessionFileSplit.title : undefined,
    nonce: sessionFileSplit?.isOpen ? 1 : 0,
  }));
  const [detailsResetNonce, setDetailsResetNonce] = useState(0);
  const [linkRequest, setLinkRequest] = useState<{ url: string; title?: string }>({ url: "" });
  const showThinking = useUiSettingsStore((s) => s.showThinking);
  const showToolCalls = useUiSettingsStore((s) => s.showToolCalls);
  const directChatSessionDisplayByAgent = useUiSettingsStore((s) => s.directChatSessionDisplayByAgent);
  const activeMiniProgramId = useEdenStore((state) => state.activeMiniProgramId);
  const setActiveMiniProgramId = useEdenStore((state) => state.setActiveMiniProgramId);

  const openHeaderDetailsDrawer = () => {
    if (detailsDrawerOpen) {
      setDetailsDrawerOpen(false);
      return;
    }
    setDetailsResetNonce((previous) => previous + 1);
    setDetailsDrawerOpen(true);
  };
  const [detailsDisplayModeRequest, setDetailsDisplayModeRequest] = useState<{
    mode: SessionDetailsDisplayMode;
    nonce: number;
  }>({ mode: "rightDock", nonce: 0 });
  const reopenDetailsPath = (request?: { path: string; root?: string }) => {
    if (!request?.path) return;
    setFileRequest({
      path: request.path,
      root: request.root,
      nonce: Date.now(),
    });
  };
  const rightDetailsPanelOpen = detailsDrawerOpen || (showDetails && !detailsAsSplit);
  const sidebarOverlayOpen =
    rightDetailsPanelOpen ||
    (!detailsAsSplit && (!!activeMiniProgramId || !!linkRequest.url));

  useEffect(() => {
    setChatDetailsOverlayOpen(sidebarOverlayOpen);
    return () => setChatDetailsOverlayOpen(false);
  }, [setChatDetailsOverlayOpen, sidebarOverlayOpen]);

  // 终端模式（CLI agent 单聊）：用真实 PTY 直接操作 agent 的原生 TUI，按会话记忆开关
  const [terminalMode, setTerminalMode] = useState<boolean>(
    () => localStorage.getItem(`ahub_terminal_mode_${sessionId}`) === "1"
  );
  useEffect(() => {
    setTerminalMode(localStorage.getItem(`ahub_terminal_mode_${sessionId}`) === "1");
  }, [sessionId]);

  useEffect(() => {
    const saved = useUiSettingsStore.getState().sessionFileSplit[sessionId];
    if (saved?.isOpen && (saved.path || saved.appId)) {
      _setShowDetails(true);
      setFileRequest((prev) => {
        if (
          prev.path === saved.path &&
          prev.root === saved.root &&
          prev.type === saved.type &&
          prev.appId === saved.appId &&
          prev.nonce > 0
        ) {
          return prev;
        }
        return {
          path: saved.path,
          root: saved.root,
          type: saved.type || (saved.path?.startsWith("mp:") || saved.appId ? "miniProgram" : "file"),
          appId: saved.appId || (saved.path?.startsWith("mp:") ? saved.path.replace(/^mp:/, "") : undefined),
          title: saved.title,
          nonce: prev.nonce ? prev.nonce + 1 : 1,
        };
      });
      onDetailsSplitOpenChange?.(true);
    } else {
      _setShowDetails(false);
      setFileRequest({ path: "", nonce: Date.now(), type: "file" });
      onDetailsSplitOpenChange?.(false);
    }
  }, [sessionId]);

  useEffect(() => {
    const measureChatLeft = () => {
      const left = Math.round(chatRootRef.current?.getBoundingClientRect().left || 0);
      setChatContentLeft((prev) => (prev === left ? prev : left));
    };

    measureChatLeft();
    window.addEventListener("resize", measureChatLeft);
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measureChatLeft) : null;
    if (observer) {
      observer.observe(document.body);
      if (chatRootRef.current?.parentElement) observer.observe(chatRootRef.current.parentElement);
    }
    return () => {
      window.removeEventListener("resize", measureChatLeft);
      observer?.disconnect();
    };
  }, [sessionId]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const query = window.matchMedia("(min-width: 768px)");
    const syncViewportMode = () => {
      setDetailsAsSplit(query.matches);
      setIsDesktopViewport(query.matches);
    };
    syncViewportMode();
    query.addEventListener?.("change", syncViewportMode);
    return () => query.removeEventListener?.("change", syncViewportMode);
  }, []);

  useEffect(() => {
    detailsPanelWidthRef.current = detailsPanelWidth;
  }, [detailsPanelWidth]);

  const handleDetailsResizeStart = (event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    setIsDetailsResizing(true);
    const rootRight = chatRootRef.current?.getBoundingClientRect().right || window.innerWidth;
    const prevCursor = document.body.style.cursor;
    const prevSelect = document.body.style.userSelect;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";

    const onMove = (moveEvent: PointerEvent) => {
      const nextWidth = clampDetailsPanelWidth(rootRight - moveEvent.clientX);
      detailsPanelWidthRef.current = nextWidth;
      setDetailsPanelWidth(nextWidth);
      setStoredDetailsPanelWidth(nextWidth);
    };
    const onUp = () => {
      document.removeEventListener("pointermove", onMove);
      document.removeEventListener("pointerup", onUp);
      document.body.style.cursor = prevCursor;
      document.body.style.userSelect = prevSelect;
      localStorage.setItem(DETAILS_PANEL_WIDTH_KEY, String(detailsPanelWidthRef.current));
      setStoredDetailsPanelWidth(detailsPanelWidthRef.current);
      setIsDetailsResizing(false);
    };

    document.addEventListener("pointermove", onMove);
    document.addEventListener("pointerup", onUp);
  };

  const toggleTerminalMode = (val: boolean) => {
    setTerminalMode(val);
    if (!val) {
      returningFromTerminalRef.current = true;
      shouldStickToBottomRef.current = true;
      isFirstRender.current = true;
      forceInitialScrollUntilRef.current = Date.now() + 250;
      setVisibleMessageCount(MESSAGE_WINDOW_INITIAL);
      // 关闭开关即结束终端进程（切到别的聊天只是 detach，进程保留）
      wsClient.send({ type: "terminal_close", data: { sessionId } });
      wsClient.getMessageHistory(sessionId);
    }
    try {
      localStorage.setItem(`ahub_terminal_mode_${sessionId}`, val ? "1" : "0");
    } catch { /* storage full / private mode */ }
  };

  // 多选收藏（仿微信长按多选）：右键任意消息进入多选模式，底部操作栏收藏为一条聊天记录
  const [selectMode, setSelectMode] = useState(false);
  const [selectedMsgIds, setSelectedMsgIds] = useState<Set<string>>(new Set());
  const [favToast, setFavToast] = useState<string | null>(null);
  // 转发：多选后把选中消息作为「聊天记录」卡片转发给其它单聊/群聊
  const [showForwardPicker, setShowForwardPicker] = useState(false);

  // 临时状态：等待回复中
  const [isWaitingForResponse, setIsWaitingForResponse] = useState(false);
  // A typing event arrives asynchronously. Keep this turn's routed agent here
  // so the interim indicator does not fall back to the group default.
  const [pendingResponseAgentId, setPendingResponseAgentId] = useState<string | null>(null);

  const toggleMsgSelected = React.useCallback((id: string) => {
    setSelectedMsgIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  const exitSelectMode = React.useCallback(() => {
    setSelectMode(false);
    setSelectedMsgIds(new Set());
  }, []);

  useEffect(() => {
    if (favToast) {
      const t = setTimeout(() => setFavToast(null), 2000);
      return () => clearTimeout(t);
    }
  }, [favToast]);

  const fileInputRef = useRef<HTMLInputElement>(null);

  // 收藏/完整会话选择器 + 待发送收藏/分享/红包
  const [showFavoritePicker, setShowFavoritePicker] = useState(false);
  const [showSessionRecordPicker, setShowSessionRecordPicker] = useState(false);
  const [pendingFavorite, setPendingFavorite] = useState<FavoriteRef | null>(null);
  const [showSharePicker, setShowSharePicker] = useState(false);
  const [sharePickerInitialTab, setSharePickerInitialTab] = useState<SharePickerTab>("article");
  const [pendingShare, setPendingShare] = useState<ShareRef | null>(null);
  // 红包（Token 红包，仿微信）：发红包弹窗开关。
  const [showRedPacketComposer, setShowRedPacketComposer] = useState(false);

  // 发红包失败提示（余额不足等）：后端经 WS 回推，WebSocketService 转成浏览器
  // 事件，这里只处理当前会话的错误，复用收藏 toast 通道展示。
  useEffect(() => {
    const onRpError = (e: Event) => {
      const detail = (e as CustomEvent).detail || {};
      if (detail.sessionId && detail.sessionId !== sessionId) return;
      setFavToast(detail.error || "红包发送失败");
    };
    const onClaimRpError = (e: Event) => {
      const detail = (e as CustomEvent).detail || {};
      setFavToast(detail.error || "领取红包失败");
    };
    const onAgentConfigWarning = (e: Event) => {
      const detail = (e as CustomEvent).detail || {};
      setFavToast(detail.message || "模型配置未生效");
    };
    window.addEventListener("ahub:redpacket-error", onRpError);
    window.addEventListener("ahub:claim-redpacket-error", onClaimRpError);
    window.addEventListener("ahub:agent-config-warning", onAgentConfigWarning);
    return () => {
      window.removeEventListener("ahub:redpacket-error", onRpError);
      window.removeEventListener("ahub:claim-redpacket-error", onClaimRpError);
      window.removeEventListener("ahub:agent-config-warning", onAgentConfigWarning);
    };
  }, [sessionId]);

  useEffect(() => {
    const onFavoriteSaveResult = (e: Event) => {
      const detail = (e as CustomEvent).detail || {};
      if (detail.sessionId && detail.sessionId !== sessionId) return;
      setFavToast(detail.success ? "已收藏" : detail.error || "收藏失败");
      setIsWaitingForResponse(false);
    };
    window.addEventListener("ahub:favorite-save-result", onFavoriteSaveResult);
    return () => window.removeEventListener("ahub:favorite-save-result", onFavoriteSaveResult);
  }, [sessionId]);

  useEffect(() => {
    const onUploadError = (e: Event) => {
      const detail = (e as CustomEvent).detail || {};
      if (detail.sessionId && detail.sessionId !== sessionId) return;
      setFavToast(detail.error || "附件上传失败");
      setIsWaitingForResponse(false);
    };
    window.addEventListener("ahub:upload-error", onUploadError);
    return () => window.removeEventListener("ahub:upload-error", onUploadError);
  }, [sessionId]);

  useEffect(() => {
    const onMessageError = (e: Event) => {
      const detail = (e as CustomEvent).detail || {};
      if (detail.sessionId && detail.sessionId !== sessionId) return;
      setFavToast(detail.error || "消息保存失败，请重试");
      setIsWaitingForResponse(false);
    };
    window.addEventListener("ahub:message-error", onMessageError);
    return () => window.removeEventListener("ahub:message-error", onMessageError);
  }, [sessionId]);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const messageListRef = useRef<HTMLDivElement>(null);
  const shouldStickToBottomRef = useRef(true);
  const isPointerDownInMessageListRef = useRef(false);
  const forceInitialScrollUntilRef = useRef(0);
  const scrollFrameRef = useRef<number | null>(null);
  const returningFromTerminalRef = useRef(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);



  const inputContainerRef = useRef<HTMLDivElement>(null);

  const sessions = useEdenStore((state) => state.sessions);
  const unreadCounts = useEdenStore((state) => state.unreadCounts);
  const [activeGroupThreadByGroup, setActiveGroupThreadByGroup] = useState<Record<string, string>>({});
  const [cloudGroupThreadsByGroup, setCloudGroupThreadsByGroup] = useState<
    Record<string, Array<{ id: string; title: string; isDefault?: boolean; createdAt?: number; updatedAt?: number }>>
  >({});
  const isCloudGroupId = Boolean(
    sessionId?.startsWith("grp_") || sessions.find((s) => s.id === sessionId)?.metadata?.channel === "group"
  );
  const activeGroupThreadId = isCloudGroupId ? activeGroupThreadByGroup[sessionId] || "default" : "default";
  const effectiveSessionId =
    isCloudGroupId && activeGroupThreadId !== "default" ? `${sessionId}::${activeGroupThreadId}` : sessionId;
  const sessionMessages = useEdenStore(
    React.useCallback((state) => state.messages.get(effectiveSessionId) || EMPTY_MESSAGES, [effectiveSessionId])
  );
  const messageHistoryLoading = useEdenStore((state) => state.messageHistoryLoading[effectiveSessionId] || false);
  const agentStatuses = useEdenStore((state) => state.agentStatuses);
  const agents = useEdenStore((state) => state.agents);
  const agentsById = React.useMemo(() => new Map(agents.map((agent) => [agent.id, agent])), [agents]);
  const agentsByName = React.useMemo(() => new Map(agents.map((agent) => [agent.name, agent])), [agents]);
  const findAgent = React.useCallback(
    (id?: string, name?: string) => (id ? agentsById.get(id) : undefined) || (name ? agentsByName.get(name) : undefined),
    [agentsById, agentsByName]
  );
  const articles = useEdenStore((state) => state.articles);
  const miniPrograms = useEdenStore((state) => state.miniPrograms);
  const setMiniPrograms = useEdenStore((state) => state.setMiniPrograms);
  const setActiveSessionId = useEdenStore((state) => state.setActiveSessionId);
  const deleteSession = useEdenStore((state) => state.deleteSession);
  const addMessage = useEdenStore((state) => state.addMessage);
  const loadMessagesFromDB = useEdenStore((state) => state.loadMessagesFromDB);
  const setMessageHistoryLoading = useEdenStore((state) => state.setMessageHistoryLoading);
  const deleteMessage = useEdenStore((state) => state.deleteMessage);
  const miniProgramTextEntities = React.useMemo<InlineTextEntity[]>(() => {
    const appsById = new Map<string, MiniProgramCatalogItem>();
    for (const app of miniPrograms || []) {
      const appId = miniProgramIdOf(app);
      if (appId) appsById.set(appId, app);
    }

    const seenLabels = new Set<string>();
    const entities: InlineTextEntity[] = [];
    const appIds = new Set([...Object.keys(KNOWN_MINI_PROGRAM_TEXT_ALIASES), ...appsById.keys()]);

    for (const appId of appIds) {
      if (!appId) continue;
      const labels = miniProgramTextLabels(appId, appsById.get(appId));

      for (const label of labels) {
        if (label.length < 2 || seenLabels.has(label)) continue;
        seenLabels.add(label);
        entities.push({
          id: appId,
          label,
          title: `打开小程序：${label}`,
          kind: "miniProgram",
        });
      }
    }

    return entities;
  }, [miniPrograms]);
  const session = React.useMemo(() => {
    const found = sessions.find((s) => s.id === sessionId);
    if (found) return found;
    if (sessionId?.startsWith("local-opt-session-") || sessionId?.startsWith("local-session-")) {
      const matchingSession = sessions.find(
        (s) => (s as any).clientRequestId === sessionId || (s as any).metadata?.clientRequestId === sessionId
      );
      if (matchingSession) return matchingSession;
    }
    if (sessionId?.startsWith("friend_dm_")) {
      const rawBody = sessionId.slice("friend_dm_".length);
      const meId = (useAuthStore as any)?.getState?.()?.user?.id || "";
      let participants: string[] = [];
      if (meId && rawBody.startsWith(`${meId}_`)) {
        participants = [meId, rawBody.slice(meId.length + 1)].filter(Boolean);
      } else if (meId && rawBody.endsWith(`_${meId}`)) {
        participants = [rawBody.slice(0, -(meId.length + 1)), meId].filter(Boolean);
      } else if (meId) {
        participants = [meId];
      }
      return {
        id: sessionId,
        name: "好友聊天",
        topic: "好友聊天",
        type: "direct_friend",
        metadata: {
          type: "direct_friend",
          kind: "friend_chat",
          participants,
        },
      } as any;
    }
    return undefined;
  }, [sessions, sessionId]);
  const isDirectFriendSession = React.useMemo(
    () => session?.type === "direct_friend" || session?.metadata?.type === "direct_friend" || sessionId?.startsWith("friend_dm_"),
    [session, sessionId]
  );

  // 统一右侧工作区（单槽位 + 顶部多 Tab：文件工作区 / 网页预览 / 扩展 Sidecar / 小程序）
  type RightWorkspaceTabKind = "files" | "link" | "extension" | "miniProgram";
  const allExtensions = useExtensionStore((s) => s.extensions);
  const sessionExtensionVisibility = useExtensionStore((s) => s.sessionExtensionVisibility);
  const activeExtensionId = useExtensionStore((s) => s.activeExtensionId);
  const isExtensionSidecarOpen = useExtensionStore((s) => s.isSidecarOpen);
  const closeExtensionSidecar = useExtensionStore((s) => s.closeSidecar);

  const activeExtensionManifest = useMemo(
    () => allExtensions.find((ext) => ext.id === activeExtensionId),
    [allExtensions, activeExtensionId]
  );
  const isExtensionAllowedInSession = useMemo(() => {
    if (!activeExtensionManifest || !activeExtensionId) return false;
    if (activeExtensionManifest.isBuiltin) return true;
    const hasChildTasks = Boolean(
      sessionId && sessions.some((s) => (s as any)?.metadata?.parent_session_id === sessionId)
    );
    const taskMemo = sessionId ? useMemoStore.getState().getMemo(sessionId, "eden.builtin.task") : undefined;
    const hasTask = Boolean(taskMemo?.content && !isSystemPlaceholderMemo(taskMemo.content));
    const roomMap = resolveRoomExtensionMap(sessionExtensionVisibility, session, sessionId, {
      hasChildTasks,
      hasSubstantiveTaskMemo: hasTask,
    });
    if (roomMap[activeExtensionId]) return true;
    if (
      activeExtensionId === "eden.builtin.task" &&
      isTaskRelatedSession(session, { hasChildTasks, hasSubstantiveTaskMemo: hasTask })
    ) {
      return true;
    }
    return false;
  }, [activeExtensionManifest, activeExtensionId, sessionExtensionVisibility, session, sessionId, sessions]);

  const filesTabOpen = Boolean(detailsAsSplit && showDetails);
  const linkTabOpen = Boolean(detailsAsSplit && linkRequest.url);
  const extensionTabOpen = Boolean(
    detailsAsSplit && isExtensionSidecarOpen && activeExtensionManifest && isExtensionAllowedInSession
  );
  const miniProgramTabOpen = Boolean(detailsAsSplit && activeMiniProgramId);

  const [workspaceTabOrder, setWorkspaceTabOrder] = useState<RightWorkspaceTabKind[]>([]);
  const [activeWorkspaceTab, setActiveWorkspaceTab] = useState<RightWorkspaceTabKind | null>(null);
  const [isWorkspaceMaximized, setIsWorkspaceMaximized] = useState(false);
  const [isExtensionRefreshing, setIsExtensionRefreshing] = useState(false);

  const activateWorkspaceTab = useCallback((kind: RightWorkspaceTabKind) => {
    setWorkspaceTabOrder((prev) => (prev.includes(kind) ? prev : [...prev, kind]));
    setActiveWorkspaceTab(kind);
  }, []);

  // 监听 4 类内容的打开/更新，自动注册并激活对应 Tab
  useEffect(() => {
    if (filesTabOpen) activateWorkspaceTab("files");
  }, [filesTabOpen, fileRequest.nonce, activateWorkspaceTab]);

  useEffect(() => {
    if (linkTabOpen) activateWorkspaceTab("link");
  }, [linkTabOpen, linkRequest.url, activateWorkspaceTab]);

  useEffect(() => {
    if (extensionTabOpen) activateWorkspaceTab("extension");
  }, [extensionTabOpen, activeExtensionId, activateWorkspaceTab]);

  useEffect(() => {
    if (miniProgramTabOpen) activateWorkspaceTab("miniProgram");
  }, [miniProgramTabOpen, activeMiniProgramId, activateWorkspaceTab]);

  // 自动清理已关闭的 Tab，并在无 Tab 时退出最大化
  const openTabFlags = useMemo(
    () => ({
      files: filesTabOpen,
      link: linkTabOpen,
      extension: extensionTabOpen,
      miniProgram: miniProgramTabOpen,
    }),
    [filesTabOpen, linkTabOpen, extensionTabOpen, miniProgramTabOpen]
  );

  const visibleWorkspaceTabKinds = useMemo(() => {
    const ordered = workspaceTabOrder.filter((kind) => openTabFlags[kind]);
    const allKinds: RightWorkspaceTabKind[] = ["files", "link", "extension", "miniProgram"];
    for (const k of allKinds) {
      if (openTabFlags[k] && !ordered.includes(k)) {
        ordered.push(k);
      }
    }
    return ordered;
  }, [workspaceTabOrder, openTabFlags]);

  useEffect(() => {
    setWorkspaceTabOrder((prev) => {
      const next = prev.filter((kind) => openTabFlags[kind]);
      if (next.length === prev.length) return prev;
      return next;
    });
    if (visibleWorkspaceTabKinds.length === 0) {
      setActiveWorkspaceTab(null);
      setIsWorkspaceMaximized(false);
    } else if (!activeWorkspaceTab || !openTabFlags[activeWorkspaceTab]) {
      setActiveWorkspaceTab(visibleWorkspaceTabKinds[visibleWorkspaceTabKinds.length - 1]);
    }
  }, [openTabFlags, visibleWorkspaceTabKinds, activeWorkspaceTab]);

  const effectiveActiveWorkspaceTab: RightWorkspaceTabKind | null =
    activeWorkspaceTab && openTabFlags[activeWorkspaceTab]
      ? activeWorkspaceTab
      : visibleWorkspaceTabKinds[visibleWorkspaceTabKinds.length - 1] ?? null;

  const hasRightWorkspaceOpen = visibleWorkspaceTabKinds.length > 0;

  useEffect(() => {
    onDetailsSplitOpenChange?.(!compact && hasRightWorkspaceOpen);
  }, [compact, hasRightWorkspaceOpen, onDetailsSplitOpenChange]);

  const handleCloseWorkspaceTab = useCallback(
    (tabId: string) => {
      const kind = tabId as RightWorkspaceTabKind;
      if (kind === "files") {
        setShowDetails(false);
        setSessionFileSplit(sessionId, null);
      } else if (kind === "link") {
        setLinkRequest({ url: "" });
      } else if (kind === "extension") {
        closeExtensionSidecar();
      } else if (kind === "miniProgram") {
        setActiveMiniProgramId(null);
      }
    },
    [sessionId, setSessionFileSplit, closeExtensionSidecar, setActiveMiniProgramId]
  );

  const handleCloseAllWorkspaceTabs = useCallback(() => {
    if (filesTabOpen) {
      setShowDetails(false);
      setSessionFileSplit(sessionId, null);
    }
    if (linkTabOpen) {
      setLinkRequest({ url: "" });
    }
    if (extensionTabOpen) {
      closeExtensionSidecar();
    }
    if (miniProgramTabOpen) {
      setActiveMiniProgramId(null);
    }
    setIsWorkspaceMaximized(false);
  }, [
    filesTabOpen,
    linkTabOpen,
    extensionTabOpen,
    miniProgramTabOpen,
    sessionId,
    setSessionFileSplit,
    closeExtensionSidecar,
    setActiveMiniProgramId,
  ]);

  const renderExtensionTabIcon = useCallback((iconName?: string) => {
    switch (iconName) {
      case "GitBranch":
      case "Brain":
        return <GitBranch size={13.5} className="text-emerald-400" />;
      case "Workflow":
        return <Workflow size={13.5} className="text-primary" />;
      case "ClipboardList":
        return <ClipboardList size={13.5} className="text-blue-400" />;
      case "ShieldCheck":
        return <ShieldCheck size={13.5} className="text-amber-400" />;
      case "Zap":
        return <Zap size={13.5} className="text-amber-400" />;
      default:
        return <Globe size={13.5} className="text-emerald-400" />;
    }
  }, []);

  const rightWorkspaceTabs = useMemo<RightWorkspaceTabItem[]>(() => {
    return visibleWorkspaceTabKinds.map((kind) => {
      if (kind === "files") {
        const fileName = fileRequest.path ? fileRequest.path.split("/").filter(Boolean).pop() : "";
        const title =
          fileRequest.type === "miniProgram"
            ? fileRequest.title || "小程序"
            : fileRequest.title || fileName || "工作区";
        return {
          id: "files",
          title,
          tooltip: fileRequest.path || title,
          icon:
            fileRequest.type === "miniProgram" ? (
              <PackageOpen size={13.5} className="text-primary" />
            ) : (
              <FolderOpen size={13.5} className="text-amber-500" />
            ),
        };
      }
      if (kind === "link") {
        let host = "网页预览";
        try {
          host = new URL(linkRequest.url).host || host;
        } catch {
          // ignore
        }
        const title = linkRequest.title?.trim() || host;
        return {
          id: "link",
          title,
          tooltip: linkRequest.url,
          icon: <Globe size={13.5} className="text-sky-500" />,
          actions: (
            <>
              <button
                type="button"
                onClick={() => window.dispatchEvent(new CustomEvent("eden:link-preview:refresh"))}
                title="刷新网页"
                className="w-8 h-8 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
              >
                <RotateCw size={14} />
              </button>
              <button
                type="button"
                onClick={() => window.open(linkRequest.url, "_blank", "noopener,noreferrer")}
                title="在浏览器中打开"
                className="w-8 h-8 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-accent transition-colors"
              >
                <ExternalLink size={14.5} />
              </button>
            </>
          ),
        };
      }
      if (kind === "extension") {
        const name = activeExtensionManifest?.name || "扩展";
        return {
          id: "extension",
          title: name,
          tooltip: session?.name ? `${name} · ${session.name}` : name,
          icon: renderExtensionTabIcon(activeExtensionManifest?.icon),
          actions: (
            <button
              type="button"
              onClick={() => {
                setIsExtensionRefreshing(true);
                window.dispatchEvent(
                  new CustomEvent("eden:extension:refresh", {
                    detail: { extensionId: activeExtensionId },
                  })
                );
                setTimeout(() => setIsExtensionRefreshing(false), 500);
              }}
              disabled={isExtensionRefreshing}
              title="提炼/刷新最新要点"
              className="w-8 h-8 flex items-center justify-center rounded-md text-muted-foreground hover:text-foreground hover:bg-accent active:scale-95 transition-all"
            >
              <RotateCw size={14} className={isExtensionRefreshing ? "animate-spin text-primary" : ""} />
            </button>
          ),
        };
      }
      const mp = (miniPrograms || []).find((p) => p.id === activeMiniProgramId);
      const mpTitle = mp?.name || activeMiniProgramId || "小程序";
      return {
        id: "miniProgram",
        title: mpTitle,
        tooltip: mpTitle,
        icon: mp ? (
          <img
            src={miniProgramIconSrc(mp)}
            alt={mpTitle}
            className="w-3.5 h-3.5 rounded-xs object-cover"
          />
        ) : (
          <PackageOpen size={13.5} className="text-primary" />
        ),
      };
    });
  }, [
    visibleWorkspaceTabKinds,
    fileRequest.path,
    fileRequest.title,
    fileRequest.type,
    linkRequest.url,
    linkRequest.title,
    activeExtensionManifest,
    activeExtensionId,
    isExtensionRefreshing,
    session?.name,
    renderExtensionTabIcon,
    miniPrograms,
    activeMiniProgramId,
  ]);
  const isCloudGroup = React.useMemo(
    () => Boolean(sessionId?.startsWith("grp_")),
    [sessionId]
  );
  const isPendingLocalSession = session?.metadata?.localPendingSession === true;
  const chatBackgroundUrl = session ? getChatBackgroundUrl(sessionId, session.metadata) : undefined;
  const isDeepSeekHarnessSession =
    session?.type === "direct" && session.agentId === "deepseek-harness@local";
  const harnessConversationSurfaceEnabled =
    isDeepSeekHarnessSession &&
    session?.metadata?.deepseekHarness?.surfacePluginId === HARNESS_CONVERSATION_SURFACE_PLUGIN_ID;
  const isFavoritesSession = React.useMemo(() => isFavoritesContactSession(session), [session]);
  const isLifestyleCurrentSession = React.useMemo(
    () => isLifestyleSession(session, agentsById),
    [session, agentsById]
  );
  const directChatSessionDisplay =
    session?.type === "direct"
      ? directChatSessionDisplayByAgent[session.agentId] || "quick"
      : "quick";
  const handleSwitchSession = React.useCallback(
    (targetSessionId: string) => {
      if (isCloudGroup) {
        const sepIdx = targetSessionId.indexOf("::");
        const nextThreadId = sepIdx === -1 ? "default" : targetSessionId.slice(sepIdx + 2) || "default";
        setActiveGroupThreadByGroup((prev) => ({ ...prev, [sessionId]: nextThreadId }));
        return;
      }
      if (fileRequest.path && showDetails) {
        const currentSaved = useUiSettingsStore.getState().sessionFileSplit[targetSessionId];
        if (!currentSaved?.isOpen) {
          useUiSettingsStore.getState().setSessionFileSplit(targetSessionId, {
            path: fileRequest.path,
            root: fileRequest.root,
            isOpen: true,
          });
        }
      }
      setActiveSessionId(targetSessionId);
    },
    [fileRequest.path, fileRequest.root, isCloudGroup, sessionId, setActiveSessionId, showDetails]
  );

  const handleCreateNewSession = React.useCallback(async () => {
    if (!session) return;
    if (isCloudGroup) {
      try {
        const created = await groupsAPI.createThread(sessionId, "新对话");
        if (!created?.id) {
          setFavToast("创建群聊新会话失败");
          return;
        }
        setCloudGroupThreadsByGroup((prev) => {
          const existing = prev[sessionId] || [
            { id: "default", title: "主会话", isDefault: true, createdAt: session.createdAt, updatedAt: session.updatedAt },
          ];
          const withoutDup = existing.filter((t) => t.id !== created.id);
          return {
            ...prev,
            [sessionId]: [withoutDup[0], created, ...withoutDup.slice(1)].filter(Boolean),
          };
        });
        setActiveGroupThreadByGroup((prev) => ({ ...prev, [sessionId]: created.id }));
      } catch (err) {
        console.error("[ChatWindow] createThread failed:", err);
        const reason = err instanceof Error && err.message ? err.message : "";
        setFavToast(reason ? `创建群子会话失败：${reason}` : "云端暂不支持创建群子会话或网络异常");
      }
      return;
    }
    const state = useEdenStore.getState();
    const blankSession = findBlankSession(state.sessions, state.messages, session);
    if (blankSession) {
      if (fileRequest.path && showDetails) {
        useUiSettingsStore.getState().setSessionFileSplit(blankSession.id, {
          path: fileRequest.path,
          root: fileRequest.root,
          isOpen: true,
        });
      }
      setActiveSessionId(blankSession.id);
      setFavToast("已切换至现有空白对话");
      return;
    }
    const clientRequestId = `local-session-${globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`}`;
    const now = Date.now();
    const inheritedMetadata: Record<string, any> = {};
    const currentMetadata = (session as any).metadata || {};
    if (currentMetadata.description) inheritedMetadata.description = currentMetadata.description;
    if (currentMetadata.working_dir) inheritedMetadata.working_dir = currentMetadata.working_dir;
    const rawAgentId =
      (session as any).agentId ||
      currentMetadata.agent_ids?.[0] ||
      currentMetadata.agentId;
    if (rawAgentId && !inheritedMetadata.agent_ids) {
      inheritedMetadata.agent_ids = [rawAgentId];
    }
    const nextMetadata = {
      ...inheritedMetadata,
      tabTitle: session.type === "direct" ? DEFAULT_SESSION_TAB_TITLE : undefined,
      localPendingSession: true,
    };
    const optimisticSession: Session = {
      ...session,
      id: clientRequestId,
      createdAt: now,
      updatedAt: now,
      lastMessage: undefined,
      metadata: nextMetadata,
    };
    if (rawAgentId && !(optimisticSession as any).agentId) {
      (optimisticSession as any).agentId = rawAgentId;
    }
    if (session.type === "group") {
      optimisticSession.name =
        session.name === "AI 团队" || session.name === "Group Chat" || !session.name
          ? "New Discussion"
          : session.name;
    }
    if (fileRequest.path && showDetails) {
      useUiSettingsStore.getState().setSessionFileSplit(clientRequestId, {
        path: fileRequest.path,
        root: fileRequest.root,
        isOpen: true,
      });
    }

    // 继承当前聊天室已配置的插件（跨新建会话保持不变）
    const roomScopeKey = getRoomScopeKey(session, session.id);
    const existingExtMap = resolveRoomExtensionMap(
      useExtensionStore.getState().sessionExtensionVisibility,
      session,
      session.id
    );
    if (existingExtMap && Object.keys(existingExtMap).length > 0) {
      useExtensionStore.getState().setSessionExtensionMap(clientRequestId, existingExtMap);
      useExtensionStore.getState().setSessionExtensionMap(roomScopeKey, existingExtMap);
    }

    useEdenStore.getState().addSession(optimisticSession);
    setActiveSessionId(clientRequestId);
    window.setTimeout(() => {
      const state = useEdenStore.getState();
      const stillPending = state.sessions.some(
        (candidate) => candidate.id === clientRequestId && candidate.metadata?.localPendingSession === true
      );
      if (!stillPending) return;
      state.removeSession(clientRequestId);
      if (state.activeSessionId === clientRequestId) {
        state.setActiveSessionId(session.id);
        setFavToast("创建会话超时，已返回原会话");
      }
    }, 15000);
    if (session.type === "direct") {
      const agentId = (session as any).agentId || (session as any).metadata?.agent_ids?.[0] || (session as any).metadata?.agentId;
      wsClient.createSession({
        type: "direct",
        agentIds: [agentId],
        sourceSessionId: session.id,
        clientRequestId,
        metadata: { ...inheritedMetadata, tabTitle: DEFAULT_SESSION_TAB_TITLE },
      });
    } else {
      const memberIds = (session as any).memberIds || (session as any).metadata?.agent_ids || [];
      const baseName =
        session.name === "AI 团队" || session.name === "Group Chat" || !session.name
          ? "New Discussion"
          : session.name;
      wsClient.createSession({
        type: "group",
        agentIds: memberIds,
        name: baseName,
        sourceSessionId: session.id,
        clientRequestId,
        metadata: inheritedMetadata,
      });
    }
  }, [fileRequest.path, fileRequest.root, isCloudGroup, session, sessionId, setActiveSessionId, setFavToast, showDetails]);

  const cloudGroupThreads = React.useMemo(() => {
    if (!isCloudGroup || !session) return [];
    const list = cloudGroupThreadsByGroup[sessionId];
    if (Array.isArray(list) && list.length > 0) return list;
    return [{ id: "default", title: "主会话", isDefault: true, createdAt: session.createdAt, updatedAt: session.updatedAt }];
  }, [cloudGroupThreadsByGroup, isCloudGroup, session, sessionId]);

  const sameAgentSessions = React.useMemo(() => {
    if (isCloudGroup && session) {
      return cloudGroupThreads.map((t) => {
        const compositeId = t.id === "default" ? sessionId : `${sessionId}::${t.id}`;
        return {
          ...session,
          id: compositeId,
          updatedAt: t.updatedAt ? t.updatedAt * 1000 : session.updatedAt,
          createdAt: t.createdAt ? t.createdAt * 1000 : session.createdAt,
          metadata: {
            ...(session.metadata || {}),
            tabTitle: t.title || (t.id === "default" ? "主会话" : "新对话"),
            threadId: t.id,
            isDefaultThread: t.id === "default",
          },
        } as Session;
      });
    }
    if (!session || session.type !== "direct") return [];
    return sessions
      .filter((s) => !s.id.startsWith("sess_ml") && hasSameSessionScope(s, session))
      .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
  }, [cloudGroupThreads, isCloudGroup, sessions, session, sessionId]);
  const showDirectSessionTabs =
    !isFavoritesSession &&
    isDesktopViewport &&
    ((session?.type === "direct" && directChatSessionDisplay === "tabs") ||
      (isCloudGroup && cloudGroupThreads.length > 1));
  const visibleSessionTabCount = React.useMemo(() => {
    if (!sessionTabViewportWidth) {
      return Math.min(SESSION_TAB_FALLBACK_COUNT, sameAgentSessions.length);
    }
    const tabWidth = 112;
    const tabDividerWidth = 4;
    return Math.min(
      sameAgentSessions.length,
      Math.max(1, Math.floor((sessionTabViewportWidth + tabDividerWidth) / (tabWidth + tabDividerWidth)))
    );
  }, [sameAgentSessions.length, sessionTabViewportWidth]);
  const visibleSessionTabs = React.useMemo(() => {
    return sameAgentSessions.slice(0, visibleSessionTabCount);
  }, [sameAgentSessions, visibleSessionTabCount]);
  const visibleSessionTabIds = React.useMemo(
    () => new Set(visibleSessionTabs.map((candidate) => candidate.id)),
    [visibleSessionTabs]
  );
  const overflowSessionTabs = React.useMemo(
    () => sameAgentSessions.filter((candidate) => !visibleSessionTabIds.has(candidate.id)),
    [sameAgentSessions, visibleSessionTabIds]
  );
  const overflowProjectFilters = React.useMemo(() => {
    const counts = new Map<string, number>();
    overflowSessionTabs.forEach((candidate) => {
      const projectPath = getSessionProjectPath(candidate);
      const projectId = projectPath || UNASSIGNED_PROJECT_ID;
      counts.set(projectId, (counts.get(projectId) || 0) + 1);
    });

    return [
      { id: "all", label: "全部项目", count: overflowSessionTabs.length, path: "" },
      ...Array.from(counts.entries())
        .map(([id, count]) => {
          const path = id === UNASSIGNED_PROJECT_ID ? "" : id;
          const label = path
            ? path.split(/[\\/]/).filter(Boolean).slice(-1)[0] || path
            : "未归档项目";
          return { id, label, count, path };
        })
        .sort((a, b) => {
          if (a.id === UNASSIGNED_PROJECT_ID) return 1;
          if (b.id === UNASSIGNED_PROJECT_ID) return -1;
          return b.count - a.count || a.label.localeCompare(b.label, "zh-CN");
        }),
    ];
  }, [overflowSessionTabs]);
  const filteredOverflowSessionTabs = React.useMemo(() => {
    if (overflowProjectFilterId === "all") return overflowSessionTabs;
    return overflowSessionTabs.filter((candidate) => {
      const projectPath = getSessionProjectPath(candidate);
      return (projectPath || UNASSIGNED_PROJECT_ID) === overflowProjectFilterId;
    });
  }, [overflowProjectFilterId, overflowSessionTabs]);
  const overflowSessionProjectGroups = React.useMemo(
    () => groupSessionsByProject(filteredOverflowSessionTabs),
    [filteredOverflowSessionTabs]
  );

  React.useEffect(() => {
    if (overflowProjectFilterId !== "all" && !overflowProjectFilters.some((filter) => filter.id === overflowProjectFilterId)) {
      setOverflowProjectFilterId("all");
    }
  }, [overflowProjectFilterId, overflowProjectFilters]);

  React.useEffect(() => {
    if (!showDirectSessionTabs || sameAgentSessions.length === 0) return;
    const header = sessionTabsHeaderRef.current;
    const viewport = sessionTabViewportRef.current;
    const trigger = overflowTabsTriggerRef.current;
    if (!header || !viewport) return;
    const syncGeometry = () => {
      setSessionTabViewportWidth(Math.round(viewport.getBoundingClientRect().width));
      updateOverflowMenuGeometry();
    };
    syncGeometry();
    const resizeObserver = new ResizeObserver(syncGeometry);
    resizeObserver.observe(header);
    resizeObserver.observe(viewport);
    if (trigger) resizeObserver.observe(trigger);
    window.addEventListener("resize", syncGeometry);
    return () => {
      resizeObserver.disconnect();
      window.removeEventListener("resize", syncGeometry);
    };
  }, [
    overflowSessionTabs.length,
    sameAgentSessions.length,
    showDirectSessionTabs,
    updateOverflowMenuGeometry,
  ]);

  const saveSessionTabTitle = React.useCallback(async (targetSessionId: string, rawTitle: string) => {
    const tabTitle = compactSessionTabTitle(rawTitle, "");
    setEditingSessionTabId(null);
    setEditingSessionTabTitle("");
    if (!tabTitle) return;
    if (isCloudGroup) {
      const sepIdx = targetSessionId.indexOf("::");
      const targetThreadId = sepIdx === -1 ? "default" : targetSessionId.slice(sepIdx + 2) || "default";
      if (targetThreadId === "default") return;
      try {
        await groupsAPI.renameThread(sessionId, targetThreadId, tabTitle);
        setCloudGroupThreadsByGroup((prev) => ({
          ...prev,
          [sessionId]: (prev[sessionId] || []).map((t) =>
            t.id === targetThreadId ? { ...t, title: tabTitle } : t
          ),
        }));
      } catch (err) {
        console.error("[ChatWindow] renameThread failed:", err);
      }
      return;
    }
    wsClient.send({
      type: "update_session",
      data: { sessionId: targetSessionId, updates: { tabTitle } },
    });
  }, [isCloudGroup, sessionId]);

  const startSessionTabTitleEdit = React.useCallback((targetSession: Session) => {
    setEditingSessionTabId(targetSession.id);
    setEditingSessionTabTitle(sessionTabTitle(targetSession));
  }, []);

  const closeSessionTab = React.useCallback(async (targetSessionId: string) => {
    if (isCloudGroup) {
      const sepIdx = targetSessionId.indexOf("::");
      const targetThreadId = sepIdx === -1 ? "default" : targetSessionId.slice(sepIdx + 2) || "default";
      if (targetThreadId === "default") {
        setFavToast("默认主会话不能关闭");
        return;
      }
      try {
        await groupsAPI.deleteThread(sessionId, targetThreadId);
        setCloudGroupThreadsByGroup((prev) => ({
          ...prev,
          [sessionId]: (prev[sessionId] || []).filter((t) => t.id !== targetThreadId),
        }));
        if (activeGroupThreadId === targetThreadId) {
          setActiveGroupThreadByGroup((prev) => ({ ...prev, [sessionId]: "default" }));
        }
      } catch (err) {
        console.error("[ChatWindow] deleteThread failed:", err);
      }
      return;
    }
    const tabIndex = sameAgentSessions.findIndex((candidate) => candidate.id === targetSessionId);
    const nextSession =
      sameAgentSessions[tabIndex + 1] ||
      sameAgentSessions[tabIndex - 1] ||
      null;

    if (targetSessionId === sessionId) {
      setActiveSessionId(nextSession?.id || null);
    }
    await deleteSession(targetSessionId);
  }, [activeGroupThreadId, deleteSession, isCloudGroup, sameAgentSessions, sessionId, setActiveSessionId, setFavToast]);

  const [visibleMessageCount, setVisibleMessageCount] = useState(MESSAGE_WINDOW_INITIAL);
  const visibleMessages = React.useMemo(() => {
    if (selectMode) return sessionMessages;
    if (sessionMessages.length <= MESSAGE_WINDOW_THRESHOLD) return sessionMessages;
    return sessionMessages.slice(Math.max(0, sessionMessages.length - visibleMessageCount));
  }, [selectMode, sessionMessages, visibleMessageCount]);
  const showHistorySkeleton = messageHistoryLoading && sessionMessages.length === 0;
  const hiddenMessageCount = Math.max(0, sessionMessages.length - visibleMessages.length);
  const isGenerating = React.useMemo(
    () =>
      isWaitingForResponse ||
      sessionMessages.some(
        (message: any) =>
          !message.isUser &&
          message.sender !== "user" &&
          message.isStreaming !== false &&
          (Boolean(message.isStreaming) ||
            Boolean(message.isUsingTool) ||
            Boolean(
              message.toolCalls &&
              message.toolCalls.some(
                (c: any) => !message.toolResults?.some((r: any) => r.toolCallId === c.id)
              )
            ))
      ),
    [isWaitingForResponse, sessionMessages]
  );
  const isGroupChat = session?.type === "group";
  const sessionAgentIds = React.useMemo(() => {
    if (!session) return new Set<string>();
    const ids = new Set<string>();
    if (session.type === "direct") {
      const agentId = (session as any).agentId;
      if (agentId) ids.add(agentId);
    } else {
      ((session as any).memberIds || []).forEach((id: string) => ids.add(id));
      const orchestratorId = (session as any).orchestratorId;
      if (orchestratorId) ids.add(orchestratorId);
    }
    return ids;
  }, [session]);
  const sessionExecutionMode =
    (session as any)?.executionMode ||
    (session?.metadata as any)?.execution_mode ||
    (session?.metadata as any)?.executionMode;
  const isCloudSession = sessionExecutionMode === "cloud";
  const cloudWorkspaceDir =
    (session?.metadata as any)?.cloud_workspace_dir ||
    (session?.metadata as any)?.cloudWorkspaceDir ||
    `~/.eden/cloud-sandboxes/Eden的云端工作空间/${session?.id || sessionId}`;
  const effectiveWorkingDir = isCloudSession
    ? cloudWorkspaceDir
    : ((session?.metadata as any)?.working_dir ?? (session?.metadata as any)?.workingDir);
  const currentSessionAgentStatuses = React.useMemo(() => {
    if (sessionAgentIds.size === 0) return [];
    return Array.from(agentStatuses.entries()).filter(([agentId]) => sessionAgentIds.has(agentId));
  }, [agentStatuses, sessionAgentIds]);
  useEffect(() => {
    if (miniPrograms.length > 0) return;

    wsClient.getMiniPrograms();
    const controller = new AbortController();
    fetchMiniProgramCatalog(controller.signal)
      .then((apps) => {
        if (apps.length > 0) setMiniPrograms(apps);
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        console.warn("[ChatWindow] failed to load mini programs", error);
      });

    return () => controller.abort();
  }, [miniPrograms.length, setMiniPrograms]);
  const awaitingUserQuestion = React.useMemo(() => {
    for (let i = sessionMessages.length - 1; i >= 0; i -= 1) {
      const msg: any = sessionMessages[i];
      if (msg?.isUser || msg?.sender === "user") return null;
      if (msg?.awaitingUserQuestion?.question) return msg.awaitingUserQuestion;
    }
    return null;
  }, [sessionMessages]);
  const activeAwaitingToolCallId = awaitingUserQuestion?.toolCallId || null;
  const inputPlaceholder = isFavoritesSession
    ? "发消息、文件或聊天记录到收藏..."
    : isPendingLocalSession
      ? "正在创建会话..."
      : awaitingUserQuestion
        ? "回复 Claude Code 的问题..."
        : isGroupChat ? "输入 @ 提及智能体..." : "输入消息...";

  // 收藏一组消息快照（消息内容落库，删聊天也不影响收藏）
  const saveFavorite = async (items: FavoriteItem[], titleOverride?: string): Promise<boolean> => {
    const isSingleImage = items.length === 1 && items[0]?.kind === "image";
    const imageFiles = isSingleImage
      ? (Array.isArray(items[0]?.files) ? items[0].files : [])
      : [];
    try {
      const res = await fetch("/api/favorites", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sessionId,
          title: titleOverride ?? (isSingleImage ? "图片收藏" : (session?.name ? `「${session.name}」的聊天记录` : "")),
          kind: isSingleImage ? "image" : "chat",
          summary: isSingleImage ? "" : undefined,
          source: isSingleImage ? "图片" : undefined,
          tags: isSingleImage ? ["图片"] : undefined,
          files: imageFiles,
          items,
        }),
      });
      const data = await res.json();
      if (data.success) return true;
      setFavToast(data.error || "收藏失败");
      return false;
    } catch {
      setFavToast("收藏失败，请稍后重试");
      return false;
    }
  };

  const sourceTitleFor = (payload: WebSelectionPayload) => {
    const title = payload.title?.trim();
    if (title) return title;
    try {
      return new URL(payload.url).host;
    } catch {
      return "网页";
    }
  };

  const webSelectionToFavItem = (payload: WebSelectionPayload) => ({
    senderName: sourceTitleFor(payload),
    avatar: "",
    content: `${payload.text}\n\n来源：${payload.url}`,
    timestamp: Date.now(),
    isUser: false,
  });

  const readImageAsDataUrl = async (src: string) => {
    if (!src) return "";
    if (src.startsWith("data:image/")) return src;
    try {
      const res = await fetch(src);
      if (!res.ok) return "";
      const blob = await res.blob();
      if (!/^image\//i.test(blob.type || "")) return "";
      return await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(reader.error || new Error("read error"));
        reader.readAsDataURL(blob);
      });
    } catch {
      return "";
    }
  };

  const messageToFavItem = async (m: any): Promise<FavoriteItem> => {
    const isMe = m.isUser;
    const senderAgent = !isMe ? findAgent(m.senderId || m.sender, m.senderName) : null;
    const attachments = getMessageAttachments(m);
    const files: UploadedFile[] = [];
    const images: string[] = [];

    for (const att of attachments) {
      if (!att) continue;
      const name = String(att.name || att.path || att.url || "附件");
      const size = Number(att.size || 0);
      const type = String(att.type || att.mime || "");
      if (isImageAttachment(att)) {
        const dataUrl = await readImageAsDataUrl(String(att.url || att.path || att.content || ""));
        if (dataUrl) {
          images.push(dataUrl);
          files.push({
            name,
            path: String(att.path || name),
            content: dataUrl,
            size,
            type: type || "image/png",
            encoding: "base64",
          });
        }
        continue;
      }
      const textContent = String(att.text || att.content || "").trim();
      if (!textContent) continue;
      files.push({
        name,
        path: String(att.path || name),
        content: textContent,
        size,
        type: type || "text/plain",
        encoding: "utf8",
      });
    }

    const attachmentNames = attachments
      .map((att: any) => String(att?.name || att?.path || att?.url || ""))
      .filter(Boolean)
      .join("\n");
    const rawContent = String(m.content || "").trim();
    const kind: NonNullable<FavoriteItem["kind"]> = images.length > 0 ? "image" : files.length > 0 ? "file" : "chat";
    const isImageOnly = kind === "image" && files.every((file) => String(file.type || "").startsWith("image/"));
    const content = isImageOnly && (!rawContent || rawContent === attachmentNames) ? "" : (rawContent || attachmentNames);
    return {
      senderName: isMe ? userDisplayName : senderAgent?.name || m.senderName || "Agent",
      avatar: isMe ? userAvatar || "" : senderAgent?.avatar || "",
      content,
      timestamp: m.timestamp,
      isUser: !!isMe,
      kind,
      summary: content,
      source: isImageOnly ? "图片" : (isMe ? userDisplayName : senderAgent?.name || m.senderName || "Agent"),
      tags: isImageOnly ? ["图片"] : [],
      files,
      images,
    };
  };

  const handleFavoriteWebSelection = async (payload: WebSelectionPayload) => {
    if (!payload.text.trim()) {
      setFavToast("请先选中要收藏的网页内容");
      return;
    }
    const title = `网页摘录：${sourceTitleFor(payload)}`;
    const ok = await saveFavorite([webSelectionToFavItem(payload)], title);
    if (ok) setFavToast("已收藏网页摘录");
  };

  const handleQuoteWebSelection = (payload: WebSelectionPayload) => {
    if (!payload.text.trim()) {
      setFavToast("请先选中要引用的网页内容");
      return;
    }
    setQuotedMessage({
      senderName: sourceTitleFor(payload),
      content: `${payload.text}\n\n来源：${payload.url}`,
    });
    textareaRef.current?.focus();
  };

  const fileSelectionToFavItem = (payload: FileSelectionPayload) => ({
    senderName: payload.path,
    avatar: "",
    content: `${payload.text}\n\n来源：${payload.path}`,
    timestamp: Date.now(),
    isUser: false,
  });

  const handleFavoriteFileSelection = async (payload: FileSelectionPayload) => {
    if (!payload.text.trim()) return;
    const filename = payload.path.replace(/[/\\]+$/, "").split(/[/\\]/).pop() || payload.path;
    const ok = await saveFavorite([fileSelectionToFavItem(payload)], `文件摘录：${filename}`);
    if (ok) setFavToast("已收藏文件摘录");
  };

  const handleQuoteFileSelection = (payload: FileSelectionPayload) => {
    if (!payload.text.trim()) return;
    setQuotedMessage({
      senderName: `文件：${payload.path}`,
      content: payload.text,
    });
    textareaRef.current?.focus();
  };

  const handleCollectFavorite = async () => {
    const picked = sessionMessages.filter(
      (m) => selectedMsgIds.has(m.id) && !m.isStreaming && (String(m.content || "").trim() || getMessageAttachments(m).length > 0)
    );
    if (picked.length === 0) {
      setFavToast("所选消息没有可收藏的内容");
      return;
    }
    const ok = await saveFavorite(await Promise.all(picked.map(messageToFavItem)));
    if (ok) {
      setFavToast(`已收藏 ${picked.length} 条消息`);
      exitSelectMode();
    }
  };

  const trimSessionFavItems = (rawItems: FavItem[], maxItems = 40, maxChars = 24000): { items: FavItem[]; omitted: number } => {
    const totalChars = rawItems.reduce((sum, it) => sum + String(it.content || "").length, 0);
    if (rawItems.length <= maxItems && totalChars <= maxChars) {
      return { items: rawItems, omitted: 0 };
    }
    const head = rawItems.slice(0, 2);
    const rest = rawItems.slice(2);
    const headChars = head.reduce((sum, it) => sum + String(it.content || "").length, 0);
    const budget = Math.max(4000, maxChars - headChars - 200);
    const tail: FavItem[] = [];
    let used = 0;
    for (let i = rest.length - 1; i >= 0; i -= 1) {
      if (tail.length >= maxItems - head.length) break;
      const item = rest[i];
      const len = String(item.content || "").length;
      if (used + len > budget && tail.length > 0) break;
      tail.push(len > budget ? { ...item, content: `${item.content.slice(0, budget)}…` } : item);
      used += len;
    }
    tail.reverse();
    const omitted = Math.max(0, rest.length - tail.length);
    if (omitted === 0) return { items: [...head, ...tail], omitted: 0 };
    const ellipsisItem: FavItem = {
      senderName: "系统提示",
      avatar: "",
      content: `…（已自动省略中间 ${omitted} 条历史消息，保留开头与最新上下文）…`,
      timestamp: tail[0]?.timestamp || Date.now(),
      isUser: false,
    };
    return { items: [...head, ellipsisItem, ...tail], omitted };
  };

  const handleSelectSessionRecord = async (sourceSession: Session) => {
    const meta = (sourceSession.metadata || {}) as Record<string, any>;
    const seedOrigin = meta.seedOrigin;

    // 1. Seed 本机其他 AI 客户端会话
    if (seedOrigin === "external" && meta.externalSource && meta.externalConvId) {
      const response = await fetch(
        `/api/seed/external/conversations/${encodeURIComponent(String(meta.externalSource))}/${encodeURIComponent(String(meta.externalConvId))}`
      );
      if (!response.ok) {
        throw new Error("本地聊天记录加载失败");
      }
      const payload: any = await response.json();
      if (!payload?.success || !Array.isArray(payload.messages)) {
        throw new Error(payload?.error || "本地聊天记录数据格式错误");
      }
      const sourceLabel = String(meta.sourceLabel || meta.agentName || payload.sourceLabel || "本地 AI");
      const rawItems: FavItem[] = payload.messages
        .filter((m: any) => String(m?.content || "").trim())
        .map((m: any) => {
          const isUser = m.role === "user" || m.role === "human";
          return {
            senderName: isUser ? "我" : String(m.senderName || sourceLabel),
            avatar: isUser ? "" : String(sourceSession.avatar || ""),
            content: String(m.content || "").trim(),
            timestamp: sourceSession.updatedAt || Date.now(),
            isUser,
          };
        });
      if (rawItems.length === 0) {
        throw new Error("该会话还没有可发送的聊天记录");
      }
      const { items, omitted } = trimSessionFavItems(rawItems);
      const displayTitle = sourceSession.name || payload.title || "未命名会话";
      setPendingFavorite({
        id: `ext-session-${meta.externalSource}-${meta.externalConvId}-${Date.now()}`,
        title: `「${sourceLabel} · ${displayTitle}」的聊天记录`,
        items,
        kind: "chat",
        source: sourceLabel,
      });
      setFavToast(
        omitted > 0
          ? `已选择 ${sourceLabel} 会话（共 ${rawItems.length} 条，已智能保留开头与最新上下文）`
          : `已选择 ${sourceLabel} 会话，共 ${items.length} 条消息`
      );
      textareaRef.current?.focus();
      return;
    }

    // 2. Seed 桌面端已采集的网页 AI 会话
    if (seedOrigin === "web_capture" && Array.isArray(meta.webMessages)) {
      const sourceLabel = String(meta.agentName || "网页 AI");
      const rawItems: FavItem[] = meta.webMessages
        .filter((m: any) => String(m?.content || "").trim())
        .map((m: any) => {
          const isUser = m.role === "user" || m.role === "human";
          return {
            senderName: isUser ? "我" : String(m.senderName || sourceLabel),
            avatar: isUser ? "" : String(sourceSession.avatar || ""),
            content: String(m.content || "").trim(),
            timestamp: m.timestamp ? new Date(m.timestamp).getTime() || Date.now() : (sourceSession.updatedAt || Date.now()),
            isUser,
          };
        });
      if (rawItems.length === 0) {
        throw new Error("该会话还没有可发送的聊天记录");
      }
      const { items, omitted } = trimSessionFavItems(rawItems);
      const displayTitle = sourceSession.name || "网页对话";
      setPendingFavorite({
        id: `web-session-${sourceSession.id}-${Date.now()}`,
        title: `「${sourceLabel} · ${displayTitle}」的聊天记录`,
        items,
        kind: "chat",
        source: sourceLabel,
      });
      setFavToast(
        omitted > 0
          ? `已选择 ${sourceLabel} 会话（共 ${rawItems.length} 条，已智能保留开头与最新上下文）`
          : `已选择 ${sourceLabel} 会话，共 ${items.length} 条消息`
      );
      textareaRef.current?.focus();
      return;
    }

    // 3. Eden 原生会话
    const response = await fetch(`/api/rooms/${encodeURIComponent(sourceSession.id)}/transcript`);
    if (!response.ok) {
      throw new Error(response.status === 404 ? "聊天记录不存在或无权访问" : "聊天记录加载失败");
    }
    const payload: any = await response.json();
    if (payload && typeof payload === "object" && payload.error) {
      throw new Error(payload.error === "Not Found" ? "聊天记录不存在或无权访问" : String(payload.error));
    }
    if (!payload || typeof payload !== "object" || !("messages" in payload) || !Array.isArray(payload.messages)) {
      throw new Error("聊天记录数据格式错误");
    }

    const sourceMessages = (payload.messages as Message[]).filter(
      (message) =>
        !message.isStreaming &&
        (String(message.content || "").trim() || getMessageAttachments(message).length > 0)
    );
    if (sourceMessages.length === 0) {
      throw new Error("该会话还没有可发送的聊天记录");
    }

    const rawItems = await Promise.all(sourceMessages.map(messageToFavItem));
    const { items, omitted } = trimSessionFavItems(rawItems);
    setPendingFavorite({
      id: `session-${sourceSession.id}-${Date.now()}`,
      title: `「${sourceSession.name || "未命名会话"}」的完整聊天记录`,
      items,
      kind: "chat",
      source: sourceSession.name || "历史会话",
    });
    setFavToast(
      omitted > 0
        ? `已选择会话（共 ${rawItems.length} 条，已智能保留开头与最新上下文）`
        : `已选择完整会话，共 ${items.length} 条消息`
    );
    textareaRef.current?.focus();
  };

  // 转发：把选中的消息打包成一张「聊天记录」卡片（与收藏同结构），发送给目标会话。
  // 复用 favorite 通道——目标会话渲染成卡片，且各类 agent 经 favorite_text_note 也能看到内容。
  const handleForwardToSessions = async (targetSessionIds: string[]) => {
    const picked = sessionMessages.filter(
      (m) => selectedMsgIds.has(m.id) && !m.isStreaming && (String(m.content || "").trim() || getMessageAttachments(m).length > 0)
    );
    if (picked.length === 0) {
      setFavToast("所选消息没有可转发的内容");
      return;
    }
    if (targetSessionIds.length === 0) return;

    const items = await Promise.all(picked.map(messageToFavItem));
    const title = session?.name ? `「${session.name}」的聊天记录` : "聊天记录";
    const favoriteTargetIds = targetSessionIds.filter((targetId) =>
      targetId === FAVORITES_CONTACT_ID || isFavoritesContactSession(sessions.find((candidate) => candidate.id === targetId))
    );
    const chatTargetIds = targetSessionIds.filter((targetId) => !favoriteTargetIds.includes(targetId));

    let savedToFavorites = false;
    if (favoriteTargetIds.length > 0) {
      savedToFavorites = await saveFavorite(items, title);
    }

    chatTargetIds.forEach((targetId) => {
      const favPayload = { id: `forward-${Date.now()}-${targetId}`, title, items };
      const isCloudTarget = targetId.startsWith("friend_dm_") || isFavoritesContactSession(sessions.find((s) => s.id === targetId)) === false;
      if (targetId.startsWith("friend_dm_")) {
        groupsAPI.sendMessage(targetId, "", {
          clientMsgId: `forward-${Date.now()}-${targetId}`,
          extra: { favorite: favPayload },
        }).catch((err) => {
          console.error("[groupsAPI.sendMessage forward error]:", err);
        });
      }
      wsClient.sendMessage({
        sessionId: targetId,
        content: "",
        favorite: favPayload,
      });
    });

    setShowForwardPicker(false);
    if (!savedToFavorites && chatTargetIds.length === 0) return;
    const completedTargets = chatTargetIds.length + (savedToFavorites ? 1 : 0);
    setFavToast(
      savedToFavorites && chatTargetIds.length === 0
        ? "已收藏聊天记录"
        : savedToFavorites
          ? `已收藏，并转发到 ${chatTargetIds.length} 个聊天`
          : `已转发到 ${completedTargets} 个聊天`
    );
    exitSelectMode();
  };

  // ── 消息操作菜单（PC 右键 / 移动端长按弹出）──────────────────────────
  const [actionMenu, setActionMenu] = useState<{ msgId: string; x: number; y: number; selectedText: string } | null>(null);
  const longPressTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  // 引用：被引用的消息在输入框上方显示一条引用条，发送时作为前缀带上
  const [quotedMessage, setQuotedMessage] = useState<{ senderName: string; content: string } | null>(null);

  // 保存用户最近选中的 Range 引用，防止右键点击或浮层渲染时丢失选区高亮
  const savedSelectionRangeRef = useRef<Range | null>(null);

  useEffect(() => {
    const handleSelectionChange = () => {
      const sel = window.getSelection?.();
      if (sel && !sel.isCollapsed && sel.rangeCount > 0) {
        savedSelectionRangeRef.current = sel.getRangeAt(0).cloneRange();
      }
    };
    document.addEventListener("selectionchange", handleSelectionChange);
    return () => document.removeEventListener("selectionchange", handleSelectionChange);
  }, []);

  // 读取「落在指定元素内」的当前选区文本（划词/双击选词）；无选区或选区不在该消息内则返回 ""
  const getSelectionWithin = React.useCallback((el: HTMLElement | null): string => {
    if (typeof window === "undefined") return "";
    const sel = window.getSelection?.();
    if (sel && !sel.isCollapsed && sel.rangeCount > 0) {
      const node = sel.anchorNode;
      const focusNode = sel.focusNode;
      if (el && ((node && el.contains(node)) || (focusNode && el.contains(focusNode)))) {
        return sel.toString().trim();
      }
    }
    if (savedSelectionRangeRef.current && el) {
      const common = savedSelectionRangeRef.current.commonAncestorContainer;
      if (common && (el.contains(common) || (common.nodeType === 3 && el.contains(common.parentNode)))) {
        return savedSelectionRangeRef.current.toString().trim();
      }
    }
    return "";
  }, []);

  const openActionMenu = React.useCallback((msgId: string, clientX: number, clientY: number, selectedText = "") => {
    const MENU_W = 168;
    const MENU_H = 240;
    const x = Math.min(clientX, window.innerWidth - MENU_W - 12);
    const y = Math.min(clientY, window.innerHeight - MENU_H - 12);

    let text = selectedText;
    if (!text && savedSelectionRangeRef.current) {
      text = savedSelectionRangeRef.current.toString().trim();
    }

    setActionMenu({ msgId, x: Math.max(12, x), y: Math.max(12, y), selectedText: text });

    // 确保选区高亮在菜单弹出后依然保持
    if (savedSelectionRangeRef.current && typeof window !== "undefined" && window.getSelection) {
      const targetRange = savedSelectionRangeRef.current;
      requestAnimationFrame(() => {
        const sel = window.getSelection();
        if (sel) {
          try {
            sel.removeAllRanges();
            sel.addRange(targetRange);
          } catch { }
        }
      });
    }
  }, []);

  const closeActionMenu = React.useCallback(() => setActionMenu(null), []);

  const actionMsg = actionMenu ? sessionMessages.find((m) => m.id === actionMenu.msgId) : null;
  // 选区优先：双击/划词选中了部分文字就用选中文本，否则用整条消息
  const actionText = actionMenu?.selectedText || actionMsg?.content || "";

  const handleMenuCopy = async () => {
    if (actionText) {
      try {
        await navigator.clipboard.writeText(actionText);
        setFavToast("已复制");
      } catch {
        setFavToast("复制失败");
      }
    }
    closeActionMenu();
  };

  const handleMenuFavorite = async () => {
    if (actionMsg) {
      const ok = await saveFavorite([await messageToFavItem(actionMsg)]);
      if (ok) setFavToast("已收藏");
    }
    closeActionMenu();
  };

  const handleMenuMultiSelect = () => {
    if (actionMenu) {
      setSelectMode(true);
      setSelectedMsgIds(new Set([actionMenu.msgId]));
    }
    closeActionMenu();
  };

  const handleMenuQuote = () => {
    if (actionMsg) {
      const isMe = actionMsg.isUser;
      const senderAgent = !isMe
        ? agents.find((a) => a.id === (actionMsg.senderId || actionMsg.sender) || a.name === actionMsg.senderName)
        : null;
      setQuotedMessage({
        senderName: isMe ? userDisplayName : senderAgent?.name || actionMsg.senderName || "Agent",
        content: actionText,
      });
      textareaRef.current?.focus();
    }
    closeActionMenu();
  };

  const handleMenuDelete = () => {
    const id = actionMenu?.msgId;
    closeActionMenu();
    if (!id) return;
    if (!window.confirm("删除这条消息？此操作不可撤销。")) return;
    // 乐观更新：本地先删，再通知后端广播给其他端
    deleteMessage(sessionId, id);
    wsClient.send({ type: "delete_message", data: { sessionId, messageId: id } });
  };

  const handleOpenShare = React.useCallback(async (share: ShareRef) => {
    if (share.type === "miniProgram") {
      const app = (miniPrograms || []).find((p) => p.id === share.id);
      const packageUrl = share.metadata?.packageUrl;
      if (!app && packageUrl) {
        setFavToast("正在从云托管下载小程序...");
        try {
          const res = await fetch("/api/miniprograms/install", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ appId: share.id, packageUrl }),
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok || !data?.success) {
            setFavToast(data?.error || "云托管小程序已过期或下载失败");
            return;
          }
          wsClient.send({ type: "get_mini_programs", data: {} });
          setFavToast("小程序已下载到本地，正在打开...");
        } catch {
          setFavToast("下载云托管小程序失败，请检查网络");
          return;
        }
      }
      const title = share.title || app?.name || share.id;
      const mpPath = `mp:${share.id}`;
      setFileRequest((prev) => ({
        path: mpPath,
        type: "miniProgram",
        appId: share.id,
        title,
        nonce: prev.nonce + 1,
      }));
      setShowDetails(true);
      setSessionFileSplit(sessionId, {
        path: mpPath,
        type: "miniProgram",
        appId: share.id,
        title,
        isOpen: true,
      });
      return;
    }
    if (share.id) {
      window.open(`/articles?articleId=${encodeURIComponent(share.id)}&embed=1`, "_blank");
      return;
    }
    if (share.url) {
      window.open(share.url, "_blank");
    }
  }, [miniPrograms, sessionId, setSessionFileSplit]);

  // 获取所有可用的 agents
  useEffect(() => {
    const unsubscribe = wsClient.subscribe((message) => {
      if (message.type === "agents_list") {
        setAllAgents(message.data.agents || []);
      }
    });

    wsClient.send({ type: "get_agents", data: {} });

    return () => unsubscribe();
  }, []);

  // 获取当前会话的成员列表（用于 @ 提及）
  const sessionMembers = React.useMemo(() => {
    if (!session || (session.type !== "group" && !isCloudGroup)) return [];

    const memberIds: string[] = (session as any).memberIds || [];
    const orchestratorId = (session as any).orchestratorId;
    const rawAgents: any[] = (session.metadata as any)?.agents || [];
    const rawUsers: any[] = (session.metadata as any)?.users || [];

    const knownUserIds = new Set<string>([
      ...rawUsers.map((u: any) => u.userId || u.id).filter(Boolean),
    ]);
    const isUserIdentifier = (id: string) => {
      if (!id || typeof id !== "string") return false;
      return id.startsWith("u_") || knownUserIds.has(id);
    };

    // 收集所有智能体 ID（去重并严格排除人类用户 ID）
    const allAgentIds = new Set<string>();
    rawAgents.forEach((a: any) => {
      const aid = a.agentId || a.id;
      if (aid && !isUserIdentifier(aid)) allAgentIds.add(aid);
    });

    memberIds.forEach((mid: string) => {
      if (mid && !isUserIdentifier(mid)) {
        const isKnownAgent =
          allAgents.some((a) => a.id === mid || a.id.startsWith(mid) || mid.startsWith(a.id)) ||
          rawAgents.some((a: any) => (a.agentId || a.id) === mid);
        if (isKnownAgent || !isCloudGroup) {
          allAgentIds.add(mid);
        }
      }
    });

    if (orchestratorId && !isUserIdentifier(orchestratorId)) {
      allAgentIds.add(orchestratorId);
    }

    const currentUserId = (useAuthStore as any)?.getState()?.user?.id;
    const groupOwnerUserId = (session as any)?.ownerUserId || (session?.metadata as any)?.ownerUserId || (session?.metadata as any)?.owner_user_id;

    const agentMembers: any[] = [];
    allAgentIds.forEach((aid) => {
      if (isUserIdentifier(aid)) return;
      const found = allAgents.find((a) => a.id === aid || a.id.startsWith(aid) || aid.startsWith(a.id));
      const rawMeta = rawAgents.find((a: any) => (a.agentId || a.id) === aid);
      if (isCloudGroup && !found && !rawMeta) return;

      const effectiveOwnerUserId = rawMeta?.ownerUserId || (isCloudGroup ? groupOwnerUserId : currentUserId);
      const isMine = isCloudGroup
        ? (rawMeta?.isMine !== undefined
            ? Boolean(rawMeta.isMine)
            : found
              ? true
              : (effectiveOwnerUserId ? effectiveOwnerUserId === currentUserId : false))
        : true; // 本地自建群全部归属于本地用户

      agentMembers.push({
        id: found?.id || aid,
        name: found?.name || rawMeta?.name || aid,
        avatar: found?.avatar || rawMeta?.avatar,
        description: found?.description || (isCloudGroup ? (isMine ? "我的智能体" : "好友的智能体") : "智能体"),
        type: "agent",
        ownerUserId: effectiveOwnerUserId,
        isMine,
      });
    });

    // 获取人类好友成员
    const humanMembers = rawUsers.map((u: any) => ({
      id: u.userId,
      name: u.displayName || u.name || "好友",
      avatar: u.avatar || getDefaultUserAvatar(u.userId),
      description: u.role === "owner" ? "群主" : "群成员",
      type: "user",
    }));

    const allMembersBeforeOwnership = [...humanMembers, ...agentMembers];
    const enrichedAgentMembers = agentMembers.map((agent) => {
      const ownership = resolveAgentOwnership(agent, allMembersBeforeOwnership, true);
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

    return [...humanMembers, ...enrichedAgentMembers];
  }, [session, allAgents, isCloudGroup]);



  // 监听会话切换，重置等待状态和首次加载状态
  useEffect(() => {
    setIsWaitingForResponse(false);
    setPendingResponseAgentId(null);
    isFirstRender.current = true;
    forceInitialScrollUntilRef.current = Date.now() + 250;
    setVisibleMessageCount(MESSAGE_WINDOW_INITIAL);
    setActiveMiniProgramId(null);
    // 切换会话退出多选模式
    setSelectMode(false);
    setSelectedMsgIds(new Set());
  }, [sessionId]);

  // 当会话 ID 发生改变时，主动向后端拉取最新的消息历史数据（双保险，防止移动端首屏时序竞争导致数据空白）
  useEffect(() => {
    if (sessionId && !isPendingLocalSession && !isDirectFriendSession && !isCloudGroup) {
      let cancelled = false;
      const timeout = window.setTimeout(() => {
        if (!cancelled) setMessageHistoryLoading(sessionId, false);
      }, 8000);
      setMessageHistoryLoading(sessionId, true);
      loadMessagesFromDB(sessionId).finally(() => {
        if (!cancelled) {
          wsClient.getMessageHistory(sessionId);
        }
      });
      return () => {
        cancelled = true;
        window.clearTimeout(timeout);
      };
    }
  }, [isPendingLocalSession, loadMessagesFromDB, sessionId, setMessageHistoryLoading, isDirectFriendSession, isCloudGroup]);

  useEffect(() => {
    if (sessionMessages.length <= MESSAGE_WINDOW_THRESHOLD) return;
    setVisibleMessageCount((count) => Math.min(Math.max(count, MESSAGE_WINDOW_INITIAL), sessionMessages.length));
  }, [sessionMessages.length]);

  const handleMessageListScroll = (e: React.UIEvent<HTMLDivElement>) => {
    const target = e.currentTarget;
    const isNearBottom = isElementNearMessageListBottom(target);
    shouldStickToBottomRef.current = isNearBottom;

    // 当用户主动向上回滚阅读历史时，立即解除强制吸底锁，绝不打断用户阅读
    if (!isNearBottom && forceInitialScrollUntilRef.current > 0) {
      forceInitialScrollUntilRef.current = 0;
    }

    if (sessionMessages.length <= visibleMessages.length) return;
    if (target.scrollTop > 72) return;

    const prevScrollHeight = target.scrollHeight;
    setVisibleMessageCount((count) => Math.min(sessionMessages.length, count + MESSAGE_WINDOW_STEP));
    requestAnimationFrame(() => {
      const nextScrollHeight = target.scrollHeight;
      target.scrollTop = nextScrollHeight - prevScrollHeight + target.scrollTop;
    });
  };

  // 监听来自 MessageContent 的 @提及 点击事件，实现弹窗联动
  useEffect(() => {
    const handleOpenAgentDetail = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      if (detail && detail.name) {
        const matchedAgent = allAgents.find(
          (a) => a.name.toLowerCase() === detail.name.toLowerCase() || a.id.toLowerCase() === detail.name.toLowerCase()
        );
        if (matchedAgent) {
          setSelectedAgentId(matchedAgent.id);
        }
      }
    };

    const handleOpenFileDetail = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      if (detail && detail.path) {
        const effectiveRoot = isCloudSession ? cloudWorkspaceDir : (detail.baseDir || effectiveWorkingDir);
        setFileRequest((prev) => ({ path: detail.path, root: effectiveRoot, nonce: prev.nonce + 1 }));
        setShowDetails(true);
        activateWorkspaceTab("files");
        setSessionFileSplit(sessionId, {
          path: detail.path,
          root: effectiveRoot,
          isOpen: true,
        });
      }
    };

    const handleOpenLinkDetail = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      if (detail && detail.url) {
        setLinkRequest({ url: detail.url, title: detail.title });
        activateWorkspaceTab("link");
      }
    };

    const handleOpenMiniProgramDetail = (e: Event) => {
      const detail = (e as CustomEvent).detail;
      if (detail && detail.appId) {
        const app = (miniPrograms || []).find((p) => p.id === detail.appId);
        const title = detail.title || app?.name || detail.appId;
        const mpPath = `mp:${detail.appId}`;

        setFileRequest((prev) => ({
          path: mpPath,
          type: "miniProgram",
          appId: detail.appId,
          title,
          nonce: prev.nonce + 1,
        }));
        setShowDetails(true);
        activateWorkspaceTab("files");
        setSessionFileSplit(sessionId, {
          path: mpPath,
          type: "miniProgram",
          appId: detail.appId,
          title,
          isOpen: true,
        });
      }
    };

    window.addEventListener("open-agent-detail", handleOpenAgentDetail);
    window.addEventListener("open-file-detail", handleOpenFileDetail);
    window.addEventListener("open-link-detail", handleOpenLinkDetail);
    window.addEventListener("open-mini-program-detail", handleOpenMiniProgramDetail);
    return () => {
      window.removeEventListener("open-agent-detail", handleOpenAgentDetail);
      window.removeEventListener("open-file-detail", handleOpenFileDetail);
      window.removeEventListener("open-link-detail", handleOpenLinkDetail);
      window.removeEventListener("open-mini-program-detail", handleOpenMiniProgramDetail);
    };
  }, [allAgents, activateWorkspaceTab, miniPrograms, sessionId, isCloudSession, cloudWorkspaceDir, effectiveWorkingDir]);

  // 监听消息列表变化，当收到非用户消息且有实际内容或结束流式时，取消等待状态
  useEffect(() => {
    if (sessionMessages.length > 0) {
      const lastMsg = sessionMessages[sessionMessages.length - 1];
      if (lastMsg.sender !== "user") {
        const cleanContent = (!lastMsg.isUser ? (lastMsg.content || "").replace(/<think>[\s\S]*?(?:<\/think>|$)/gi, "").replace(/<\/think>/gi, "") : lastMsg.content || "").trim();
        const hasContent = Boolean(cleanContent);
        const hasTool = !!(lastMsg.isUsingTool || (lastMsg.toolCalls && lastMsg.toolCalls.length > 0));
        if (!lastMsg.isStreaming || hasContent || hasTool) {
          setIsWaitingForResponse(false);
          setPendingResponseAgentId(null);
          useEdenStore.getState().setSessionRunningState(sessionId, null);
        }
      }
    }
  }, [sessionMessages]);

  const isFirstRender = useRef(true);

  const lastVisibleMessage = visibleMessages[visibleMessages.length - 1];
  const isElementNearMessageListBottom = (el: HTMLDivElement) => {
    return el.scrollHeight - el.scrollTop - el.clientHeight < 160;
  };

  const isUserSelectingOrInteracting = React.useCallback(() => {
    const el = messageListRef.current;
    if (!el) return false;
    // 1. 用户当前正按住鼠标/触控板交互（准备拖选、划词或长按）
    if (isPointerDownInMessageListRef.current) return true;
    // 2. 检查是否存在活跃的非折叠选区（用户已选中消息文本）
    if (typeof window !== "undefined") {
      const sel = window.getSelection();
      if (sel && !sel.isCollapsed && sel.rangeCount > 0) {
        const anchorNode = sel.anchorNode;
        if (anchorNode && el.contains(anchorNode)) {
          return true;
        }
      }
    }
    return false;
  }, []);

  const scrollMessageListToBottom = React.useCallback((behavior: ScrollBehavior = "auto") => {
    if (scrollFrameRef.current != null) {
      window.cancelAnimationFrame(scrollFrameRef.current);
    }

    scrollFrameRef.current = window.requestAnimationFrame(() => {
      scrollFrameRef.current = null;
      const el = messageListRef.current;
      if (!el) return;

      // 用户正在选中文本或与消息进行交互，严禁程序强行滚底造成选区漂移
      if (isUserSelectingOrInteracting()) {
        return;
      }

      shouldStickToBottomRef.current = true;
      if (behavior === "smooth") {
        el.scrollTo({ top: el.scrollHeight, behavior });
      } else {
        el.scrollTop = el.scrollHeight;
      }
    });
  }, [isUserSelectingOrInteracting]);

  useEffect(() => () => {
    if (scrollFrameRef.current != null) {
      window.cancelAnimationFrame(scrollFrameRef.current);
    }
  }, []);

  useEffect(() => {
    if (visibleMessages.length > 0 || isWaitingForResponse) {
      const isInitialPhase = isFirstRender.current || Date.now() < forceInitialScrollUntilRef.current;
      if (!isInitialPhase && !shouldStickToBottomRef.current) return;
      if (isUserSelectingOrInteracting()) return;

      const shouldFollowImmediately = isInitialPhase || !!lastVisibleMessage?.isStreaming;
      scrollMessageListToBottom(shouldFollowImmediately ? "auto" : "smooth");

      if (isFirstRender.current) {
        isFirstRender.current = false;
        // 首屏渲染完成后，使用 requestAnimationFrame 进行单次兜底吸底，应对字体与图片异步排版变高
        window.requestAnimationFrame(() => {
          if (shouldStickToBottomRef.current && !isUserSelectingOrInteracting()) {
            scrollMessageListToBottom("auto");
          }
        });
      }
    }
  }, [
    sessionId,
    lastVisibleMessage?.id,
    lastVisibleMessage?.content,
    lastVisibleMessage?.isStreaming,
    visibleMessages.length,
    sessionMessages.length,
    isWaitingForResponse,
    scrollMessageListToBottom,
    isUserSelectingOrInteracting,
  ]);



  /**
   * 读取文件内容
   */
  const readFileContent = readFileAsAttachment;

  /**
   * 发送消息
   */
  const handleSend = async (content: string) => {
    if (isPendingLocalSession) return;
    if (!content.trim() && selectedFiles.length === 0 && !pendingFavorite && !pendingShare) return;

    debugLog("🖱️ Handle send clicked, value:", content);
    const messageId = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`;
    if (
      session?.type === "direct" &&
      (!session.metadata?.tabTitle || session.metadata.tabTitle === DEFAULT_SESSION_TAB_TITLE) &&
      content.trim()
    ) {
      wsClient.send({
        type: "update_session",
        data: {
          sessionId,
          updates: { tabTitle: compactSessionTabTitle(content) },
        },
      });
    }

    // 读取并处理文件
    let uploadedFiles = undefined;
    if (selectedFiles.length > 0) {
      try {
        const filePromises = selectedFiles.map(async (file) => {
          const { content: fileContent, encoding } = await readFileContent(file);
          return {
            name: file.name,
            path: file.webkitRelativePath || file.name,
            content: fileContent,
            size: file.size,
            type: file.type,
            encoding,
          };
        });
        uploadedFiles = await Promise.all(filePromises);
        debugLog(`📁 Uploading ${uploadedFiles.length} files to backend`);
      } catch (error) {
        console.error("❌ Error reading files:", error);
        setFavToast("附件读取失败，消息未发送，请检查文件后重试");
        return;
      }
    }

    // 引用：作为结构化字段随 metadata 带上（正文保持干净）。后端渲染成回复卡片，
    // 并通过 quote_text_note 折进发给 AI 的上下文，全部 agent 类型都能看到。
    const mentionedAgent = isGroupChat
      ? sessionMembers.find((agent) => containsExactMention(content, agent.name))
      : null;
    const previousAgentMessage = [...sessionMessages]
      .reverse()
      .find((message: any) => !message.isUser && message.sender !== "user" && message.senderId !== "WebUser");
    const previousRespondingAgent = previousAgentMessage
      ? findAgent(previousAgentMessage.senderId || previousAgentMessage.sender, previousAgentMessage.senderName) ||
      sessionMembers.find(
        (agent) =>
          agent.id === (previousAgentMessage.senderId || previousAgentMessage.sender) ||
          agent.name === previousAgentMessage.senderName
      )
      : null;
    // Match the server routing rule: an explicit @ wins; otherwise a group
    // message continues with the last agent that actually replied.
    setPendingResponseAgentId(mentionedAgent?.id || previousRespondingAgent?.id || null);
    const currentUserId = (useAuthStore as any)?.getState()?.user?.id;
    const optimisticMessage: Message = {
      id: messageId,
      sessionId: effectiveSessionId,
      sender: "user",
      senderId: currentUserId || "WebUser",
      senderName: userDisplayName,
      content,
      timestamp: Date.now(),
      isUser: true,
      files: uploadedFiles,
      favorite: pendingFavorite || undefined,
      share: pendingShare || undefined,
      quote: quotedMessage
        ? { senderName: quotedMessage.senderName, content: quotedMessage.content }
        : undefined,
      isMine: true,
    } as any;
    addMessage(optimisticMessage);

    // 云端好友单聊与多端云端群聊：先同步发送到云端网关
    let cloudGroupTargetAgentIds: string[] = [];
    if (isDirectFriendSession || isCloudGroup) {
      try {
        await groupsAPI.sendMessage(sessionId, content, {
          clientMsgId: messageId,
          client_msg_id: messageId,
          ...(isCloudGroup && activeGroupThreadId !== "default" ? { threadId: activeGroupThreadId } : {}),
          extra: {
            files: uploadedFiles,
            favorite: pendingFavorite || undefined,
            share: pendingShare || undefined,
            quote: quotedMessage ? { senderName: quotedMessage.senderName, content: quotedMessage.content } : undefined,
          },
        });
      } catch (err) {
        console.error("[groupsAPI.sendMessage] error:", err);
        useEdenStore.getState().deleteMessage?.(effectiveSessionId, messageId);
        setFavToast("消息发送到云端失败，请重试");
        return;
      }

      if (isDirectFriendSession) {
        clearChatDraft(sessionId);
        setSelectedFiles([]);
        setPendingFavorite(null);
        setPendingShare(null);
        setQuotedMessage(null);
        return;
      }

      // 云端群聊：严格判断是否应由“我本地”的智能体响应
      const { shouldTriggerLocal, targetAgentIds } = getTargetLocalAgentsForGroupMessage(
        content,
        sessionMembers,
        sessionMessages
      );

      if (!shouldTriggerLocal) {
        clearChatDraft(sessionId);
        setSelectedFiles([]);
        setPendingFavorite(null);
        setPendingShare(null);
        setQuotedMessage(null);
        // 如果群里有其他人的 AI，虽然不由我本地执行，但预期对方客户端或云端会回复，展示有时限的等待状态
        const hasAnyAgents = sessionMembers.some((m: any) => m.type === "agent");
        if (hasAnyAgents) {
          setIsWaitingForResponse(true);
          window.setTimeout(() => {
            setIsWaitingForResponse(false);
          }, 20000);
        }
        return;
      }

      cloudGroupTargetAgentIds = targetAgentIds;
    }

    const currentGroupAgentIds = sessionMembers
      .filter((m: any) => m.type === "agent" || (!m.userId && (m.id?.includes("@") || allAgents.some((a) => a.id === m.id))))
      .map((m: any) => m.id);
    const effectiveAgentIds = isCloudGroup ? cloudGroupTargetAgentIds : currentGroupAgentIds;

    const currentGroupUsers = sessionMembers
      .filter((m: any) => m.type === "user" || m.userId)
      .map((m: any) => ({
        id: m.id || m.userId,
        name: m.name || m.displayName || "群成员",
        role: m.description?.includes("群主") ? "owner" : "member",
      }));

    webSocketService.clearSessionCancelled(effectiveSessionId);
    const activeExecutionMode = isCloudSession ? "cloud" : (sessionExecutionMode || "local");
    wsClient.sendMessage({
      id: messageId,
      sessionId: effectiveSessionId,
      senderName: userDisplayName,
      content,
      agentIds: effectiveAgentIds,
      users: currentGroupUsers,
      files: uploadedFiles,
      favorite: pendingFavorite || undefined,
      share: pendingShare || undefined,
      quote: quotedMessage
        ? { senderName: quotedMessage.senderName, content: quotedMessage.content }
        : undefined,
      execution_mode: activeExecutionMode,
      executionMode: activeExecutionMode,
      metadata: {
        execution_mode: activeExecutionMode,
        executionMode: activeExecutionMode,
      },
    } as any);

    const shouldWait = !isFavoritesSession;
    setIsWaitingForResponse(shouldWait); // 收藏联系人不会触发 Agent 回复
    if (shouldWait) {
      useEdenStore.getState().setSessionRunningState(effectiveSessionId, {
        status: "waiting",
        timestamp: Date.now(),
      });
    }

    clearChatDraft(sessionId);
    setSelectedFiles([]); // 发送后自动清除已选本地文件
    setPendingFavorite(null); // 清除待发送收藏
    setPendingShare(null); // 清除待发送分享
    setQuotedMessage(null); // 清除引用
  };

  const handleDirectSendMessage = (text: string) => {
    if (!text || !text.trim()) return;
    const currentUserId = (useAuthStore as any)?.getState()?.user?.id;
    const messageId = globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`;
    const optimisticMessage: any = {
      id: messageId,
      sessionId: effectiveSessionId,
      sender: "user",
      senderId: currentUserId || "WebUser",
      senderName: userDisplayName,
      content: text,
      timestamp: Date.now(),
      isUser: true,
      isMine: true,
    };
    addMessage(optimisticMessage);

    let cloudGroupTargetAgentIds: string[] = [];
    if (isDirectFriendSession || isCloudGroup) {
      groupsAPI.sendMessage(
        sessionId,
        text,
        {
          clientMsgId: messageId,
          client_msg_id: messageId,
          ...(isCloudGroup && activeGroupThreadId !== "default" ? { threadId: activeGroupThreadId } : {}),
        }
      ).catch((err) => {
        console.error("[groupsAPI.sendMessage] error:", err);
        useEdenStore.getState().deleteMessage?.(effectiveSessionId, messageId);
        setFavToast("消息发送到云端失败，请重试");
      });
      if (isDirectFriendSession) {
        return;
      }

      const { shouldTriggerLocal, targetAgentIds } = getTargetLocalAgentsForGroupMessage(
        text,
        sessionMembers,
        sessionMessages
      );

      if (!shouldTriggerLocal) {
        const hasAnyAgents = sessionMembers.some((m: any) => m.type === "agent");
        if (hasAnyAgents) {
          setIsWaitingForResponse(true);
        }
        return;
      }

      cloudGroupTargetAgentIds = targetAgentIds;
    }

    const currentGroupAgentIds = sessionMembers
      .filter((m: any) => m.type === "agent" || (!m.userId && (m.id?.includes("@") || allAgents.some((a) => a.id === m.id))))
      .map((m: any) => m.id);
    const effectiveAgentIds = isCloudGroup ? cloudGroupTargetAgentIds : currentGroupAgentIds;

    const currentGroupUsers = sessionMembers
      .filter((m: any) => m.type === "user" || m.userId)
      .map((m: any) => ({
        id: m.id || m.userId,
        name: m.name || m.displayName || "群成员",
        role: m.description?.includes("群主") ? "owner" : "member",
      }));

    webSocketService.clearSessionCancelled(effectiveSessionId);
    const activeExecutionMode = isCloudSession ? "cloud" : (sessionExecutionMode || "local");
    wsClient.sendMessage({
      id: messageId,
      sessionId: effectiveSessionId,
      senderName: userDisplayName,
      content: text,
      agentIds: effectiveAgentIds,
      users: currentGroupUsers,
      execution_mode: activeExecutionMode,
      executionMode: activeExecutionMode,
      metadata: {
        execution_mode: activeExecutionMode,
        executionMode: activeExecutionMode,
      },
    } as any);
    if (!isFavoritesSession && !isDirectFriendSession) {
      setIsWaitingForResponse(true);
      useEdenStore.getState().setSessionRunningState(sessionId, {
        status: "waiting",
        timestamp: Date.now(),
      });
    }
  };


  // 云端好友单聊与多端云端群聊：从云端拉取历史消息并轮询同步
  React.useEffect(() => {
    if (!isDirectFriendSession && !isCloudGroup) return;
    let isCancelled = false;

    // 立即解除 loading，避免一直处于加载态
    setMessageHistoryLoading(effectiveSessionId, false);

    const syncCloudThreads = async () => {
      if (!isCloudGroup) return;
      try {
        const threads = await groupsAPI.fetchThreads(sessionId);
        if (!isCancelled && Array.isArray(threads) && threads.length > 0) {
          setCloudGroupThreadsByGroup((prev) => {
            const cur = prev[sessionId] || [];
            const same =
              cur.length === threads.length &&
              cur.every((t, idx) => t.id === threads[idx].id && t.title === threads[idx].title);
            return same ? prev : { ...prev, [sessionId]: threads };
          });
        }
      } catch (_) {
        // 云端尚未升级 threads 接口时静默回退到默认主会话
      }
    };

    const syncCloudMessages = async () => {
      try {
        const msgs = await groupsAPI.fetchMessages(
          sessionId,
          50,
          null,
          isCloudGroup ? activeGroupThreadId : null
        );
        if (isCancelled || !Array.isArray(msgs)) return;

        // 识别外部好友发入群聊、且尚未被处理的消息，仅当其目标智能体归属于“我”时，才向本地 AI 引擎转发触发回复
        if (isCloudGroup && !isDirectFriendSession) {
          const currentUserId = (useAuthStore as any)?.getState()?.user?.id;
          const myAgentsInGroup = sessionMembers.filter((m: any) => m.type === "agent" && m.isMine);

          if (myAgentsInGroup.length > 0) {
            const rawUsers: any[] = (session?.metadata as any)?.users || [];
            const currentGroupUsers = sessionMembers
              .filter((m: any) => m.type === "user" || m.userId)
              .map((m: any) => ({
                id: m.id || m.userId,
                name: m.name || m.displayName || "群成员",
                role: m.description?.includes("群主") ? "owner" : "member",
              }));
            const fallbackUsers = rawUsers.map((u: any) => ({
              id: u.userId || u.id,
              name: u.displayName || u.name || "群成员",
              role: u.role || "member",
            }));
            const activeUsers = currentGroupUsers.length > 0 ? currentGroupUsers : fallbackUsers;

            for (let i = 0; i < msgs.length; i++) {
              const cloudMsg = msgs[i];
              if (!cloudMsg || !cloudMsg.id) continue;

              const isFromOtherUser =
                !cloudMsg.isMine &&
                !cloudMsg.isAi &&
                cloudMsg.sender !== "agent" &&
                (cloudMsg as any).sender_type !== "agent" &&
                cloudMsg.senderId !== currentUserId &&
                cloudMsg.senderId !== "WebUser";

              if (isFromOtherUser && cloudMsg.content) {
                if (!forwardedGroupMsgIds.has(cloudMsg.id)) {
                  // 检查此条消息是否应该由“我本地”归属的智能体响应
                  const { shouldTriggerLocal, targetAgentIds } = getTargetLocalAgentsForGroupMessage(
                    cloudMsg.content,
                    sessionMembers,
                    msgs.slice(0, i)
                  );

                  if (shouldTriggerLocal && targetAgentIds.length > 0) {
                    // 逐个检查目标本地 AI 是否已回复，避免好友的 AI 先回复后误静默自己的 AI
                    const pendingTargetAgentIds = targetAgentIds.filter((tid) => {
                      const targetAgentObj = myAgentsInGroup.find((a: any) => a.id === tid);
                      const alreadyReplied = msgs.slice(i + 1).some((subsequent) => {
                        const isAgentMsg =
                          subsequent.isAi ||
                          subsequent.sender === "agent" ||
                          (subsequent as any).sender_type === "agent";
                        if (!isAgentMsg) return false;
                        const subOwner = (subsequent as any).agentOwnerUserId || (subsequent as any).extra?.agentOwnerUserId;
                        if (subOwner && currentUserId && subOwner !== currentUserId) return false;
                        return (
                          subsequent.senderId === tid ||
                          (targetAgentObj?.name && subsequent.senderName === targetAgentObj.name && (!subOwner || subOwner === currentUserId))
                        );
                      });
                      return !alreadyReplied;
                    });

                    // 仅当仍有未回复的目标本地 AI，且消息发生在近 10 分钟内时，向本地 AI 转发触发响应
                    const isRecent = Date.now() - (cloudMsg.timestamp || 0) < 600000;
                    if (pendingTargetAgentIds.length > 0 && isRecent) {
                      recordForwardedGroupMsgId(cloudMsg.id);
                      console.log("[ChatWindow] Forwarding friend group message to local AI:", cloudMsg, "targets:", pendingTargetAgentIds);
                      wsClient.sendMessage({
                        id: cloudMsg.id,
                        sessionId: effectiveSessionId,
                        senderName: cloudMsg.senderName || "好友",
                        content: cloudMsg.content,
                        agentIds: pendingTargetAgentIds,
                        users: activeUsers,
                      } as any);
                      setIsWaitingForResponse(true);
                    } else {
                      recordForwardedGroupMsgId(cloudMsg.id);
                    }
                  }
                }
              }
            }
          }
        }

        const rawMsgsMap = useEdenStore.getState().messages;
        const currentMsgs = rawMsgsMap instanceof Map
          ? (rawMsgsMap.get(effectiveSessionId) || [])
          : (rawMsgsMap[effectiveSessionId] || []);
        const hasChanges =
          msgs.length !== currentMsgs.length ||
          msgs.some((m, idx) => {
            const cur = currentMsgs[idx];
            if (!cur || m.id !== cur.id) return true;
            if (m.redPacket && JSON.stringify(m.redPacket) !== JSON.stringify(cur.redPacket)) return true;
            return false;
          });
        if (msgs.length > 0 && hasChanges) {
          const calibratedMsgs = msgs.map((cloudMsg) => {
            const localMsg = currentMsgs.find(
              (m: any) =>
                m.id === cloudMsg.id ||
                (m.content === cloudMsg.content && Math.abs((m.timestamp || 0) - (cloudMsg.timestamp || 0)) < 20000)
            );
            // 本地如果已知是 AI 生成，坚决保留 AI 身份属性与头像，绝不被云端旧数据降级
            if (localMsg && (!localMsg.isUser || localMsg.sender === "agent" || (localMsg as any).isAi)) {
              return {
                ...cloudMsg,
                ...localMsg,
                sender: "agent",
                isUser: false,
                isMine: false,
                isAi: true,
              };
            }

            // 仅对非人类用户消息按已知智能体校准（避免昵称恰好与 AI 同名的人类好友被误判为 AI）
            if (!cloudMsg.isUser || cloudMsg.isAi || cloudMsg.sender === "agent") {
              const matchedAgent = allAgents.find(
                (a) =>
                  a.id === cloudMsg.senderId ||
                  a.name === cloudMsg.senderName ||
                  a.id === cloudMsg.sender
              );
              if (matchedAgent) {
                return {
                  ...cloudMsg,
                  sender: "agent",
                  senderId: matchedAgent.id,
                  senderName: matchedAgent.name,
                  senderAvatar: matchedAgent.avatar,
                  isUser: false,
                  isMine: false,
                  isAi: true,
                };
              }
            }

            return cloudMsg;
          });

          useEdenStore.getState().setMessages(effectiveSessionId, calibratedMsgs);
          useEdenStore.getState().clearUnreadCount(sessionId);
          groupsAPI.markAsRead(sessionId).catch(() => { });
          const lastCalibrated = calibratedMsgs[calibratedMsgs.length - 1];
          if (lastCalibrated && (lastCalibrated.isAi || lastCalibrated.sender === "agent" || !lastCalibrated.isUser) && !lastCalibrated.isStreaming) {
            setIsWaitingForResponse(false);
            setPendingResponseAgentId(null);
            useEdenStore.getState().setSessionRunningState(effectiveSessionId, null);
          }
        }
      } catch (err) {
        console.debug("[ChatWindow] syncCloudMessages error:", err);
      } finally {
        if (!isCancelled) {
          setMessageHistoryLoading(effectiveSessionId, false);
        }
      }
    };

    syncCloudThreads();
    syncCloudMessages();
    const timer = setInterval(() => {
      syncCloudThreads();
      syncCloudMessages();
    }, 2500);
    return () => {
      isCancelled = true;
      clearInterval(timer);
    };
  }, [sessionId, effectiveSessionId, activeGroupThreadId, isDirectFriendSession, isCloudGroup, session, sessionMembers, allAgents, setMessageHistoryLoading]);

  React.useEffect(() => {
    const handleSubmitAnswer = (e: Event) => {
      const customEvt = e as CustomEvent;
      const answer = customEvt.detail?.answer;
      if (typeof answer === "string" && answer.trim()) {
        handleDirectSendMessage(answer.trim());
      }
    };
    window.addEventListener("eden:submit-answer", handleSubmitAnswer);
    return () => window.removeEventListener("eden:submit-answer", handleSubmitAnswer);
  }, [sessionId, isFavoritesSession]);

  /**
   * File selection handler
   */
  const handleFileClick = () => {
    fileInputRef.current?.click();
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      const newFiles = Array.from(e.target.files);
      setSelectedFiles(prev => [...prev, ...newFiles]);
      // 重置 input 的 value 从而允许重复选择同名文件
      e.target.value = "";
    }
  };

  // 检测当前是否处于 Electron 桌面客户端环境中
  const isElectron =
    typeof window !== "undefined" &&
    window.navigator &&
    (hasNativeViewApi() ||
      window.navigator.userAgent.toLowerCase().includes("electron") ||
      window.location.search.includes("preload="));

  // 提取 Electron 传参的本地 preload 绝对路径
  const urlParams = new URLSearchParams(window.location.search);
  const rawPreloadPath = urlParams.get("preload") || undefined;
  let preloadPath = undefined;
  if (rawPreloadPath) {
    if (rawPreloadPath.startsWith("file://") || rawPreloadPath.startsWith("asar://")) {
      preloadPath = rawPreloadPath;
    } else {
      preloadPath = rawPreloadPath.includes(".asar")
        ? `asar://${rawPreloadPath}`
        : `file://${rawPreloadPath}`;
    }
  }

  const directAgentId = session?.type === "direct" ? (session as any).agentId : null;
  const sessionMemberIds: string[] =
    (session as any)?.memberIds ||
    (session as any)?.metadata?.agent_ids ||
    (session as any)?.metadata?.agentIds ||
    [];
  const groupTerminalAgentId =
    session?.type === "group" && sessionMemberIds.length === 1
      ? sessionMemberIds[0]
      : null;
  const terminalAgentId = directAgentId || groupTerminalAgentId;
  const terminalAgent = terminalAgentId
    ? agents.find((a) => {
      if (!a) return false;
      if (a.id === terminalAgentId || (a as any).displayId === terminalAgentId) return true;
      const normA = a.id.replace(/@.*$/, "").toLowerCase();
      const normTarget = terminalAgentId.replace(/@.*$/, "").toLowerCase();
      return normA === normTarget || a.name?.toLowerCase() === normTarget;
    })
    : null;
  const directAgent = directAgentId
    ? (agents.find((a) => {
      if (!a) return false;
      if (a.id === directAgentId || (a as any).displayId === directAgentId) return true;
      const normA = a.id.replace(/@.*$/, "").toLowerCase();
      const normTarget = directAgentId.replace(/@.*$/, "").toLowerCase();
      return normA === normTarget || a.name?.toLowerCase() === normTarget;
    }) as AgentDefinition | undefined)
    : null;
  const handleCancelGeneration = React.useCallback(() => {
    setIsWaitingForResponse(false);
    webSocketService.cancelGeneration(sessionId, directAgentId || undefined);
  }, [sessionId, directAgentId]);

  const isWebAgent = directAgent?.type === "web";
  const webUrl = directAgent?.metadata?.url as string | undefined;
  const supportsTerminal =
    !!(terminalAgent?.metadata as any)?.supportsTerminal ||
    !!(terminalAgent as any)?.supportsTerminal ||
    Boolean(
      terminalAgent?.id?.includes("qwen-code") ||
      terminalAgent?.name?.includes("qwen-code") ||
      (typeof terminalAgentId === "string" && terminalAgentId.includes("qwen-code"))
    );
  const terminalActive = !isCloudSession && supportsTerminal && terminalMode;

  useEffect(() => {
    if (terminalActive || !returningFromTerminalRef.current) return;

    returningFromTerminalRef.current = false;
    shouldStickToBottomRef.current = true;
    isFirstRender.current = true;
    forceInitialScrollUntilRef.current = Date.now() + 250;
    setVisibleMessageCount(MESSAGE_WINDOW_INITIAL);
    wsClient.getMessageHistory(sessionId);
    requestAnimationFrame(() => scrollMessageListToBottom("auto"));
  }, [terminalActive, sessionId, scrollMessageListToBottom]);

  debugLog("=== ChatWindow WebAgent Debug ===");
  debugLog("session id:", sessionId);
  debugLog("session:", session);
  debugLog("directAgentId:", directAgentId);
  debugLog("agents list:", agents);
  debugLog("directAgent found:", directAgent);
  debugLog("isWebAgent:", isWebAgent, "webUrl:", webUrl);

  if (!session) {
    return (
      <div className="flex items-center justify-center h-full">
        <div className="text-center text-wechat-text-secondary">
          <p className="text-lg">会话不存在</p>
        </div>
      </div>
    );
  }

  return (
    <div ref={chatRootRef} className="chat-mobile-surface flex h-full relative bg-premium-bg-main overflow-hidden">
      <div ref={chatColumnRef} className="flex flex-col flex-1 h-full min-h-0 min-w-0 relative">
        {/* 顶部标题栏 */}
        {!isWebAgent && !compact && (
          <ChatWindowTopBar
            session={session}
            sessionId={effectiveSessionId}
            agents={agents}
            sessions={sessions}
            isCloudSession={isCloudSession}
            isDirectFriendSession={isDirectFriendSession}
            isLifestyleCurrentSession={isLifestyleCurrentSession}
            isFavoritesSession={isFavoritesSession}
            showDirectSessionTabs={showDirectSessionTabs}
            visibleSessionTabs={visibleSessionTabs}
            overflowSessionTabs={overflowSessionTabs}
            overflowProjectFilters={overflowProjectFilters}
            overflowProjectFilterId={overflowProjectFilterId}
            setOverflowProjectFilterId={setOverflowProjectFilterId}
            overflowSessionProjectGroups={overflowSessionProjectGroups}
            overflowMenuGeometry={overflowMenuGeometry}
            updateOverflowMenuGeometry={updateOverflowMenuGeometry}
            sessionTabsHeaderRef={sessionTabsHeaderRef}
            sessionTabViewportRef={sessionTabViewportRef}
            overflowTabsTriggerRef={overflowTabsTriggerRef}
            editingSessionTabId={editingSessionTabId}
            editingSessionTabTitle={editingSessionTabTitle}
            setEditingSessionTabId={setEditingSessionTabId}
            setEditingSessionTabTitle={setEditingSessionTabTitle}
            saveSessionTabTitle={saveSessionTabTitle}
            startSessionTabTitleEdit={startSessionTabTitleEdit}
            handleSwitchSession={handleSwitchSession}
            closeSessionTab={closeSessionTab}
            handleCreateNewSession={handleCreateNewSession}
            openHeaderDetailsDrawer={openHeaderDetailsDrawer}
            setActiveSessionId={setActiveSessionId}
            unreadCounts={unreadCounts}
          />
        )}

        <div className="flex-1 min-h-0 overflow-hidden relative z-0">
          {terminalActive ? (
            <div className="h-full bg-premium-bg-main">
              <React.Suspense fallback={<div className="h-full" aria-busy="true" />}>
                <PtyTerminal
                  sessionId={sessionId}
                  agentName={terminalAgent?.name}
                  darkOnly={!!(terminalAgent?.metadata as any)?.terminalDarkOnly}
                />
              </React.Suspense>
            </div>
          ) : isWebAgent && webUrl ? (
            <WebAgentSurface
              webUrl={webUrl}
              isElectron={isElectron}
              preloadPath={preloadPath}
              sessionAgentId={(session as any).agentId}
              directAgent={directAgent}
            />
          ) : activeTab === "chat" ? (
            /* 消息区域 */
            <div
              className={`h-full flex flex-col relative min-h-0 ${chatBackgroundUrl ? "bg-cover bg-center bg-no-repeat" : ""
                }`}
              style={chatBackgroundUrl ? { backgroundImage: `url(${chatBackgroundUrl})` } : undefined}
            >
              {harnessConversationSurfaceEnabled && session ? (
                <HarnessConversationSurface
                  sessionId={sessionId}
                  onExitSurface={() => {
                    wsClient.send({
                      type: "update_session",
                      data: {
                        sessionId,
                        updates: { deepseekHarness: { surfacePluginId: null } },
                      },
                    });
                  }}
                />
              ) : (
                <>
                  <div
                    ref={messageListRef}
                    onScroll={handleMessageListScroll}
                    onPointerDown={() => { isPointerDownInMessageListRef.current = true; }}
                    onPointerUp={() => { isPointerDownInMessageListRef.current = false; }}
                    onPointerCancel={() => { isPointerDownInMessageListRef.current = false; }}
                    className={`chat-message-scrollbar flex-1 min-h-0 overflow-y-auto py-4 sm:py-5 space-y-3 pb-7 overscroll-contain ${isCompressedView ? "px-3 sm:px-3.5" : "px-3 sm:px-6"}`}
                  >
                    {hiddenMessageCount > 0 && (
                      <button
                        type="button"
                        onClick={() => setVisibleMessageCount((count) => Math.min(sessionMessages.length, count + MESSAGE_WINDOW_STEP))}
                        className="mx-auto flex h-8 items-center rounded-md border border-premium-border/60 bg-transparent px-3 text-xs font-medium text-premium-text-tertiary hover:text-premium-text-secondary hover:bg-premium-bg-hover transition-colors"
                      >
                        加载更早的 {hiddenMessageCount} 条消息
                      </button>
                    )}
                    {showHistorySkeleton ? (
                      <MessageHistorySkeleton />
                    ) : visibleMessages.map((message, index) => (
                      <ChatMessageItem
                        key={message.id}
                        message={message}
                        sessionId={sessionId || message.sessionId || (message as any).roomId}
                        session={session}
                        index={index}
                        previousMessage={index > 0 ? visibleMessages[index - 1] : null}
                        isGroupChat={session?.type === "group"}
                        isDirectFriendSession={isDirectFriendSession}
                        isCompressedView={isCompressedView}
                        isCloudSession={isCloudSession}
                        userDisplayName={userDisplayName}
                        userAvatar={userAvatar}
                        selectedMsgIds={selectedMsgIds}
                        selectMode={selectMode}
                        toggleMsgSelected={toggleMsgSelected}
                        openActionMenu={openActionMenu}
                        findAgent={findAgent}
                        directAgent={directAgent}
                        setSelectedAgentId={setSelectedAgentId}
                        effectiveWorkingDir={effectiveWorkingDir}
                        miniProgramTextEntities={miniProgramTextEntities}
                        sessionMembers={sessionMembers}
                        activeAwaitingToolCallId={activeAwaitingToolCallId}
                        handleOpenShare={handleOpenShare}
                        navigate={navigate}
                        longPressTimer={longPressTimer}
                        getSelectionWithin={getSelectionWithin}
                        onCancelGeneration={handleCancelGeneration}
                        friendAvatar={resolveUserAvatarUrl(session?.avatar) || (isDirectFriendSession ? getDefaultUserAvatar((session as any)?.metadata?.friend_user_id || session?.id) : undefined)}
                      />
                    ))}
                    {/* Agent 状态实时显示 */}
                    {(() => {
                      const memberIds = (session as any).memberIds || [];
                      const orchestratorId = (session as any).orchestratorId;
                      const hasAgents = session.type === "direct" || memberIds.length > 0 || !!orchestratorId;

                      if (!hasAgents || isDirectFriendSession) return null;

                      const streamingAgentMessages = sessionMessages.filter((m: any) =>
                        !m.isUser && m.sender !== "user" && m.isStreaming
                      );
                      const hasVisibleStreamingBubble = streamingAgentMessages.some((m: any) =>
                        hasVisibleStreamingMessageContent(m, {
                          showThinking,
                          showToolCalls,
                          activeAwaitingToolCallId,
                        })
                      );

                      // Only suppress the bottom Working... placeholder when a streaming agent
                      // message is actually rendering visible content or process trace in the list.
                      if (hasVisibleStreamingBubble) return null;

                      const hiddenStreamingMsg = streamingAgentMessages[streamingAgentMessages.length - 1];
                      if (!isWaitingForResponse && currentSessionAgentStatuses.length === 0 && !hiddenStreamingMsg) {
                        return null;
                      }

                      // Get actual agent data for the statuses
                      const statusAgents = currentSessionAgentStatuses.map(([id, status]) => {
                        const agent = agentsById.get(id);
                        return { id, status, agent };
                      });

                      // Prefer the server's active agent; while its first status event is
                      // in flight, retain the agent selected by this turn's routing or the
                      // hidden streaming message's sender.
                      const firstAgent = statusAgents[0];
                      const hiddenStreamingAgentId =
                        hiddenStreamingMsg?.senderId ||
                        (hiddenStreamingMsg as any)?.sender_id ||
                        (hiddenStreamingMsg?.sender !== "agent" ? hiddenStreamingMsg?.sender : undefined);
                      const hiddenStreamingAgent = hiddenStreamingAgentId
                        ? (agentsById.get(hiddenStreamingAgentId) ||
                          sessionMembers.find((agent) => agent.id === hiddenStreamingAgentId))
                        : undefined;
                      const pendingAgent = pendingResponseAgentId
                        ? agentsById.get(pendingResponseAgentId) || sessionMembers.find((agent) => agent.id === pendingResponseAgentId)
                        : undefined;
                      const fallbackAgentId =
                        session.type === "direct"
                          ? (session as any).agentId
                          : orchestratorId || memberIds[0];
                      const fallbackAgent = fallbackAgentId ? agentsById.get(fallbackAgentId) : undefined;
                      const statusAgentId = firstAgent?.id || hiddenStreamingAgentId || pendingAgent?.id || fallbackAgentId;
                      const statusAgent =
                        (firstAgent?.agent ||
                          hiddenStreamingAgent ||
                          pendingAgent ||
                          fallbackAgent) as AgentDefinition | undefined;
                      const isUsingTool = statusAgents.some(({ status }) => status.status === "using_tool");

                      return (
                        <div className="flex justify-start gap-2.5 sm:gap-3 items-end animate-in fade-in slide-in-from-bottom-1 duration-200">
                          <div
                            onClick={() => statusAgentId && setSelectedAgentId(statusAgentId)}
                            className={`w-8 h-8 sm:w-9 sm:h-9 rounded-xl overflow-hidden border border-premium-border/20 p-0.5 flex-shrink-0 flex items-center justify-center ${statusAgentId ? "cursor-pointer" : ""}`}
                          >
                            <AgentAvatar
                              agentId={statusAgent?.id || statusAgentId}
                              agentType={statusAgent?.type}
                              avatar={statusAgent?.avatar}
                              name={statusAgent?.name}
                              url={statusAgent?.metadata?.url}
                              size={36}
                              imageClassName="h-full w-full rounded-lg object-cover"
                              textClassName="text-base"
                            />
                          </div>
                          <div className="flex items-center gap-2 min-h-8 px-1 max-w-[280px] sm:max-w-[420px] overflow-hidden select-none">
                            <LoaderCircle size={14} className="text-primary animate-spin shrink-0" />
                            <span className="text-sm font-medium text-muted-foreground flex items-center min-w-0">
                              {isUsingTool ? "正在调用工具…" : "Working…"}
                            </span>
                          </div>
                        </div>
                      );
                    })()}


                    <div ref={messagesEndRef} />
                  </div>



                  {/* 多选收藏提示 toast */}
                  {favToast && (
                    <div className="absolute bottom-28 left-1/2 -translate-x-1/2 z-50 px-4 py-2 rounded-xl bg-black/75 text-white text-sm shadow-lg animate-in fade-in slide-in-from-bottom-2 duration-200">
                      {favToast}
                    </div>
                  )}

                  {/* 转发目标选择器（仿微信：选择一个/多个聊天转发） */}
                  {showForwardPicker && (
                    <ForwardPicker
                      sessions={sessions}
                      agents={agents}
                      currentSessionId={sessionId}
                      count={selectedMsgIds.size}
                      onConfirm={handleForwardToSessions}
                      onClose={() => setShowForwardPicker(false)}
                    />
                  )}

                  {/* 多选模式：底部操作栏替换输入区（仿微信多选） */}
                  {!compact && (selectMode ? (
                    <div className={`relative px-3 py-3 sm:px-5 z-20 border-t border-premium-border/60 animate-in slide-in-from-bottom-2 duration-200 ${chatBackgroundUrl ? "bg-premium-bg-main/80 backdrop-blur-sm" : "bg-premium-bg-main"
                      }`}>
                      <div className="max-w-4xl mx-auto flex items-center justify-between">
                        <span className="text-sm font-medium text-premium-text-secondary">
                          已选 {selectedMsgIds.size} 条消息
                        </span>
                        <div className="flex items-center gap-2">
                          <button
                            onClick={exitSelectMode}
                            className="h-9 px-4 rounded-lg text-sm font-medium text-premium-text-secondary bg-transparent border border-border hover:bg-muted transition-colors"
                          >
                            取消
                          </button>
                          <button
                            onClick={() => {
                              if (selectedMsgIds.size === 0) return;
                              setShowForwardPicker(true);
                            }}
                            disabled={selectedMsgIds.size === 0}
                            className={`h-9 px-4 rounded-lg text-sm font-medium flex items-center gap-1.5 transition-colors ${selectedMsgIds.size > 0
                              ? "text-premium-text-primary bg-muted border border-border hover:opacity-80 active:scale-95"
                              : "text-muted-foreground bg-muted border border-border cursor-not-allowed opacity-65"
                              }`}
                          >
                            <Send size={15} />
                            转发
                          </button>
                          <button
                            onClick={handleCollectFavorite}
                            disabled={selectedMsgIds.size === 0}
                            className={`h-9 px-4 rounded-lg text-sm font-medium flex items-center gap-1.5 transition-colors ${selectedMsgIds.size > 0
                              ? "bg-primary text-primary-foreground shadow-md shadow-primary/20 hover:opacity-90 active:scale-95"
                              : "text-muted-foreground bg-muted border border-border cursor-not-allowed opacity-65"
                              }`}
                          >
                            <Star size={15} />
                            收藏
                          </button>
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div
                      className={`relative flex-shrink-0 px-3 py-3 sm:px-5 z-20 border-t border-premium-border/60 ${chatBackgroundUrl ? "bg-premium-bg-main/80 backdrop-blur-sm" : "bg-premium-bg-main"
                        }`}
                    >
                      {/* 隐藏的本地文件上传 input */}
                      <input
                        type="file"
                        ref={fileInputRef}
                        style={{ display: "none" }}
                        onChange={handleFileChange}
                        multiple
                      />

                      {/* 收藏选择器弹窗 */}
                      {showFavoritePicker && (
                        <FavoritePicker
                          onClose={() => setShowFavoritePicker(false)}
                          onSelect={(fav) => {
                            setPendingFavorite(fav);
                            setShowFavoritePicker(false);
                          }}
                        />
                      )}

                      {showSessionRecordPicker && (
                        <SessionRecordPicker
                          sessions={sessions}
                          currentSessionId={sessionId}
                          onClose={() => setShowSessionRecordPicker(false)}
                          onSelect={handleSelectSessionRecord}
                          onDelete={deleteSession}
                          agents={agents}
                        />
                      )}

                      {/* 公众号 / 小程序分享选择器 */}
                      {showSharePicker && (
                        <SharePicker
                          sessionId={sessionId}
                          articles={articles}
                          miniPrograms={miniPrograms}
                          initialTab={sharePickerInitialTab}
                          onClose={() => setShowSharePicker(false)}
                          onSelect={async (share) => {
                            setShowSharePicker(false);
                            if (share.type === "miniProgram") {
                              const app = (miniPrograms || []).find((p) => p.id === share.id);
                              if (app && !app.isRemote && !app.isBuiltin) {
                                setFavToast("正在打包并上传小程序到云托管...");
                                try {
                                  const res = await fetch(
                                    `/api/miniprograms/${encodeURIComponent(share.id)}/publish-temp`,
                                    { method: "POST" }
                                  );
                                  const data = await res.json().catch(() => ({}));
                                  if (!res.ok || !data?.success || !data?.downloadUrl) {
                                    setFavToast(data?.error || "云托管上传失败，无法发送给好友");
                                    return;
                                  }
                                  setPendingShare({
                                    ...share,
                                    metadata: {
                                      ...(share.metadata || {}),
                                      packageUrl: data.downloadUrl,
                                      expiresAt: data.expiresAt ? String(data.expiresAt) : undefined,
                                    },
                                  });
                                  setFavToast("已上传云托管（1天内有效，≤100MB）");
                                  return;
                                } catch {
                                  setFavToast("上传云托管失败，请检查网络连接");
                                  return;
                                }
                              }
                            }
                            setPendingShare(share);
                          }}
                        />
                      )}

                      <div
                        ref={inputContainerRef}
                        className="w-full max-w-4xl min-w-0 mx-auto flex flex-col gap-2"
                      >
                        <ChatInputSuite
                          sessionId={sessionId}
                          isPendingLocalSession={isPendingLocalSession}
                          isGenerating={isGenerating}
                          inputPlaceholder={inputPlaceholder}
                          sessionMembers={sessionMembers}
                          quotedMessage={quotedMessage}
                          onClearQuotedMessage={() => setQuotedMessage(null)}
                          pendingFavorite={pendingFavorite}
                          onClearPendingFavorite={() => setPendingFavorite(null)}
                          pendingShare={pendingShare}
                          onClearPendingShare={() => setPendingShare(null)}
                          selectedFiles={selectedFiles}
                          onSelectedFilesChange={setSelectedFiles}
                          onFileClick={handleFileClick}
                          onOpenFavoritePicker={() => setShowFavoritePicker(true)}
                          onOpenSessionRecordPicker={() => setShowSessionRecordPicker(true)}
                          onOpenSharePicker={(type) => {
                            setSharePickerInitialTab(type);
                            setShowSharePicker(true);
                          }}
                          onOpenRedPacketComposer={() => setShowRedPacketComposer(true)}
                          onSend={handleSend}
                          onCancelGeneration={handleCancelGeneration}
                        />
                      </div>
                    </div>
                  ))}
                </>
              )}
            </div>
          ) : (
            <div className="h-full bg-premium-bg-main relative animate-in fade-in duration-300">
              <div className="absolute inset-0 overflow-y-auto p-8">
                <div className="max-w-4xl mx-auto">
                  <React.Suspense fallback={<div className="min-h-[320px]" aria-busy="true" />}>
                    <FileExplorerView files={selectedFiles} />
                  </React.Suspense>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* 统一右侧并排工作区（文件 / 网页预览 / 扩展 Sidecar / 小程序多标签槽位） */}
      <RightWorkspacePanel
        isOpen={detailsAsSplit && hasRightWorkspaceOpen}
        tabs={rightWorkspaceTabs}
        activeTabId={effectiveActiveWorkspaceTab}
        onSelectTab={(tabId) => setActiveWorkspaceTab(tabId as RightWorkspaceTabKind)}
        onCloseTab={handleCloseWorkspaceTab}
        onCloseAll={handleCloseAllWorkspaceTabs}
        width={detailsPanelWidth}
        isResizing={isDetailsResizing}
        onResizeStart={handleDetailsResizeStart}
        isMaximized={isWorkspaceMaximized}
        onToggleMaximize={() => setIsWorkspaceMaximized((prev) => !prev)}
      >
          {effectiveActiveWorkspaceTab === "files" && filesTabOpen && (
            <React.Suspense fallback={<div className="min-h-[360px]" aria-busy="true" />}>
              <SessionDetails
                sessionId={sessionId}
                isOpen={showDetails}
                onClose={() => handleCloseWorkspaceTab("files")}
                requestFilePath={fileRequest.path}
                requestFileRoot={fileRequest.root}
                requestNonce={fileRequest.nonce}
                requestType={fileRequest.type}
                requestAppId={fileRequest.appId}
                requestTitle={fileRequest.title}
                onActiveFileChange={(file) => {
                  if (file?.path) {
                    setFileRequest((prev) => ({
                      path: file.path,
                      root: file.root,
                      type: file.type,
                      appId: file.appId,
                      title: file.title,
                      nonce: prev.nonce,
                    }));
                    setSessionFileSplit(sessionId, {
                      path: file.path,
                      root: file.root,
                      type: file.type,
                      appId: file.appId,
                      title: file.title,
                      isOpen: true,
                    });
                  }
                }}
                supportsTerminal={supportsTerminal}
                terminalMode={terminalMode}
                onToggleTerminalMode={toggleTerminalMode}
                onFavoriteFileSelection={handleFavoriteFileSelection}
                onQuoteFileSelection={handleQuoteFileSelection}
                embedded
                onDockToDrawer={() => handleCloseWorkspaceTab("files")}
              />
            </React.Suspense>
          )}

          {linkTabOpen && (
            <div className={effectiveActiveWorkspaceTab === "link" ? "h-full w-full flex flex-col min-h-0" : "hidden"}>
              <LinkSidebar
                embedded
                isOpen={effectiveActiveWorkspaceTab === "link" && !detailsDrawerOpen && !!linkRequest.url}
                url={linkRequest.url}
                title={linkRequest.title}
                onFavoriteSelection={handleFavoriteWebSelection}
                onQuoteSelection={handleQuoteWebSelection}
                onClose={() => handleCloseWorkspaceTab("link")}
              />
            </div>
          )}

          {effectiveActiveWorkspaceTab === "extension" && extensionTabOpen && (
            <ChatExtensionSidecar
              embedded
              sessionId={sessionId}
              isGroupChat={isGroupChat}
              messages={sessionMessages}
              activeAgents={
                isGroupChat
                  ? ((session as any)?.memberIds || [])
                  : (directAgentId ? [directAgentId] : [])
              }
              sessionName={session.name}
              onSendMessage={(content) => {
                handleDirectSendMessage(content);
              }}
            />
          )}

          {effectiveActiveWorkspaceTab === "miniProgram" && miniProgramTabOpen && activeMiniProgramId && (
            <React.Suspense fallback={<div className="min-h-[360px]" aria-busy="true" />}>
              <MiniProgramWorkspace
                appId={activeMiniProgramId}
                sessionId={sessionId}
                hideHeader
                onClose={() => handleCloseWorkspaceTab("miniProgram")}
              />
            </React.Suspense>
          )}
      </RightWorkspacePanel>

      {isDetailsResizing && (
        <div className="fixed inset-0 z-[90] cursor-col-resize" style={{ touchAction: "none" }} />
      )}

      {/* 右侧边缘扩展快捷入口 Rail */}
      <ChatExtensionRail sessionId={sessionId} />

      {/* 移动端/窄屏兜底：保留小程序与网页的抽屉形态 */}
      {!detailsAsSplit && (
        <>
          <DockedPanel
            isOpen={!!activeMiniProgramId}
            mode="right"
            onClose={() => setActiveMiniProgramId(null)}
            storageKey="sessionWorkspacePanelWidth"
            defaultWidth={560}
            minWidth={360}
            className="!shadow-xl"
          >
            {activeMiniProgramId && (
              <React.Suspense fallback={<div className="min-h-[360px]" aria-busy="true" />}>
                <MiniProgramWorkspace
                  appId={activeMiniProgramId}
                  sessionId={sessionId}
                  onClose={() => setActiveMiniProgramId(null)}
                />
              </React.Suspense>
            )}
          </DockedPanel>

          <LinkSidebar
            isOpen={!!linkRequest.url}
            url={linkRequest.url}
            title={linkRequest.title}
            dockSide="right"
            onFavoriteSelection={handleFavoriteWebSelection}
            onQuoteSelection={handleQuoteWebSelection}
            onClose={() => setLinkRequest({ url: "" })}
          />
        </>
      )}

      {/* 右上角 ⋮ 聊天详情轻抽屉（带遮罩、点空白关闭） */}
      {rightDetailsPanelOpen && (
        <React.Suspense fallback={<div className="fixed inset-y-0 right-0 w-[min(100vw,320px)]" aria-busy="true" />}>
          <SessionDetails
            sessionId={sessionId}
            isOpen={rightDetailsPanelOpen}
            onClose={() => {
              if (detailsDrawerOpen) {
                setDetailsDrawerOpen(false);
                return;
              }
              setShowDetails(false);
            }}
            requestFilePath={detailsDrawerOpen ? undefined : fileRequest.path}
            requestFileRoot={detailsDrawerOpen ? undefined : fileRequest.root}
            requestNonce={detailsDrawerOpen ? undefined : fileRequest.nonce}
            requestType={detailsDrawerOpen ? undefined : fileRequest.type}
            requestAppId={detailsDrawerOpen ? undefined : fileRequest.appId}
            requestTitle={detailsDrawerOpen ? undefined : fileRequest.title}
            resetToMainNonce={detailsResetNonce}
            supportsTerminal={supportsTerminal}
            terminalMode={terminalMode}
            onToggleTerminalMode={toggleTerminalMode}
            onFavoriteFileSelection={handleFavoriteFileSelection}
            onQuoteFileSelection={handleQuoteFileSelection}
            leftDockWidth={chatContentLeft}
            displayModeRequest={detailsDisplayModeRequest}
            onDockToSplit={(request) => {
              setDetailsDrawerOpen(false);
              _setShowDetails(true);
              setPreferredSessionDetailsDisplayMode("leftDock");
              reopenDetailsPath(request);
              activateWorkspaceTab("files");
              if (request?.path) {
                setSessionFileSplit(sessionId, {
                  path: request.path,
                  root: request.root,
                  isOpen: true,
                });
              }
            }}
          />
        </React.Suspense>
      )}

      {/* 微信级 AI 联系人名片弹窗 */}
      <AgentProfileCardModal
        agentId={selectedAgentId}
        onClose={() => setSelectedAgentId(null)}
        currentSessionId={sessionId}
      />

      <ChatWindowOverlays
        actionMenu={actionMenu}
        closeActionMenu={closeActionMenu}
        handleMenuFavorite={handleMenuFavorite}
        handleMenuMultiSelect={handleMenuMultiSelect}
        handleMenuCopy={handleMenuCopy}
        handleMenuQuote={handleMenuQuote}
        handleMenuDelete={handleMenuDelete}
        showRedPacketComposer={showRedPacketComposer}
        setShowRedPacketComposer={setShowRedPacketComposer}
        session={session}
        sessionId={sessionId}
        isGroupChat={isGroupChat}
        directAgentId={directAgentId}
        agents={agents}
      />
    </div>
  );
}
