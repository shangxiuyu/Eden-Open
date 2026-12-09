import React, { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { MoreVertical, Paperclip, Plus, Check, Star, Copy, CheckCheck, Quote, Trash2, X, Send, Newspaper, PackageOpen, Search, LoaderCircle, ChevronDown, FolderOpen, Wallet, Coins, ArrowRight, Cloud } from "lucide-react";
import { useEdenStore } from "~/store/useEdenStore";
import { useUiSettingsStore } from "~/store/uiSettingsStore";
import { wsClient } from "~/utils/WebSocketClient";
import { isSilenceMarker } from "~/utils/silenceMarker";
import { MODAL_LAYER_CLASS, ModalPortal } from "@/components/ui/ModalPortal";
import { useAuthStore } from "@/store/authStore";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import { MessageContent, LiveThinkingPhrase } from "../../common/MessageContent";
import { TokenExhaustedCard, isTokenExhaustedMessage } from "../../chat/TokenExhaustedCard";
import { useSmoothStreamBuffer } from "../../common/IncrementalMarkdownView";
import type { InlineTextEntity } from "../../common/MarkdownView";
import { FavoriteCard } from "../../common/FavoritePicker";
import { RedPacketCard, type RedPacketInfo } from "../../common/RedPacketComposer";
import type { AgentDefinition, FavoriteRef, Message, Session, ShareRef, UploadedFile } from "@shared/types";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import { UserAvatar } from "@/components/common/UserAvatar";
import { miniProgramIconSrc } from "~/utils/miniProgramIcons";
import {
  fetchMiniProgramCatalog,
  type MiniProgramCatalogItem,
} from "~/utils/miniProgramCatalog";
import { DEFAULT_USER_AVATAR, getDefaultUserAvatar, resolveUserAvatarUrl } from "~/constants/userAvatar";
import {
  attachmentResourceUrl,
  getMessageAttachments,
  isImageAttachment,
  isProtectedUploadUrl,
} from "~/utils/chatAttachments";
import { useProtectedMediaUrl } from "../../common/MarkdownView";

export const DEFAULT_SESSION_TAB_TITLE = "新对话";
export const SESSION_TAB_TITLE_MAX_LENGTH = 32;

export function hasVisibleStreamingMessageContent(
  message: Message | any,
  options: {
    showThinking: boolean;
    showToolCalls: boolean;
    activeAwaitingToolCallId?: string | null;
  },
): boolean {
  if (!message) return false;
  if (getMessageAttachments(message).length > 0) return true;
  const favorite = (message as any).favorite;
  if (favorite && (favorite.items?.length || 0) > 0) return true;
  const share = (message as any).share;
  if (share && share.id && share.title) return true;
  const redPacket = (message as any).redPacket;
  if (redPacket && redPacket.id) return true;
  if (isTokenExhaustedMessage(message)) return true;

  const rawText = String(message.content || "");
  let inlineReasoning: string | undefined;
  let bodyText = rawText;
  if (bodyText) {
    const thinkMatch = bodyText.match(/<think>([\s\S]*?)(?:<\/think>|$)/i);
    if (thinkMatch) {
      inlineReasoning = thinkMatch[1].trim();
      bodyText = bodyText
        .replace(/<think>[\s\S]*?(?:<\/think>|$)/gi, "")
        .replace(/<\/think>/gi, "")
        .trim();
    } else if (bodyText.includes("</think>")) {
      bodyText = bodyText.replace(/<\/think>/gi, "").trim();
    }
  }

  const effectiveReasoning = message.reasoning || inlineReasoning;
  const hasReasoning = Boolean(effectiveReasoning && String(effectiveReasoning).trim());
  const hasToolData = Boolean(
    (message.toolCalls && message.toolCalls.length > 0) ||
      (message.toolResults && message.toolResults.length > 0)
  );
  const isToolActive = Boolean(message.isUsingTool);
  const hasVisibleProcess =
    isToolActive ||
    (hasReasoning && options.showThinking) ||
    (hasToolData && (options.showToolCalls || isToolActive));
  const hasAwaiting = Boolean(
    (message as any).awaitingUserQuestion &&
      (message as any).awaitingUserQuestion.toolCallId === options.activeAwaitingToolCallId
  );
  const trimmedBody = bodyText.trim();
  const hasVisibleBody =
    Boolean(trimmedBody) &&
    !isSilenceMarker(bodyText, { partial: Boolean(message.isStreaming) });

  return hasVisibleBody || hasVisibleProcess || hasAwaiting;
}

function splitSectionIntoBubbles(text: string, allowItemSplit: boolean): string[] {
  const trimmed = text.trim();
  const lines = trimmed.replace(/\r\n/g, "\n").split("\n");
  const rawParagraphs: string[] = [];
  let currentBlock: string[] = [];
  let inCode = false;

  for (const line of lines) {
    if (line.trim().startsWith("```")) inCode = !inCode;
    if (!inCode && line.trim() === "") {
      if (currentBlock.length > 0) {
        rawParagraphs.push(currentBlock.join("\n").trim());
        currentBlock = [];
      }
    } else {
      currentBlock.push(line);
    }
  }
  if (currentBlock.length > 0) rawParagraphs.push(currentBlock.join("\n").trim());
  if (rawParagraphs.length <= 1) return [trimmed];

  const isLeadIntro = (p: string, idx: number) => {
    if (idx !== 0 || p.length > 80) return false;
    return /[:：]$/.test(p) || /(汇报|看了一下|给你.*选择|说明如下|情况是这样|总结一下|先说结论|值得你花时间|动机，大概率是这样|给你整理|挑了.*条)/.test(p);
  };

  const isNumberedItem = (p: string) => {
    return /^(\*{0,2}(?:#+\s*)?[0-9]{1,2}[.、｜|\]）\)]\s*)/.test(p);
  };

  const isFollowUp = (p: string, idx: number, total: number) => {
    if (idx !== total - 1 || idx === 0 || p.length > 95) return false;
    return /[?？]$/.test(p.trim()) || /^(要不要|你看|你定|你觉得|如果需要|需要我|建议|你来决定|随时告诉我|如何？|也可以先调调)/.test(p.trim());
  };

  const numberedCount = rawParagraphs.filter(isNumberedItem).length;
  const isItemListing = allowItemSplit && numberedCount >= 2;

  const bubbles: string[] = [];
  let bodyAccumulator: string[] = [];

  for (let i = 0; i < rawParagraphs.length; i++) {
    const p = rawParagraphs[i];

    if (i === 0 && isLeadIntro(p, 0)) {
      bubbles.push(p);
      continue;
    }

    if (i === rawParagraphs.length - 1 && isFollowUp(p, i, rawParagraphs.length)) {
      if (bodyAccumulator.length > 0) {
        bubbles.push(bodyAccumulator.join("\n\n"));
        bodyAccumulator = [];
      }
      bubbles.push(p);
      continue;
    }

    if (isItemListing && isNumberedItem(p)) {
      if (bodyAccumulator.length > 0) {
        bubbles.push(bodyAccumulator.join("\n\n"));
        bodyAccumulator = [];
      }
      bodyAccumulator.push(p);
      continue;
    }

    bodyAccumulator.push(p);
  }

  if (bodyAccumulator.length > 0) {
    bubbles.push(bodyAccumulator.join("\n\n"));
  }

  return bubbles.length > 0 ? bubbles : [trimmed];
}

/**
 * 微信式智能语义气泡切分算法
 * 1. 显式标记优先：[BREAK] 或 ||| 直接切分；
 * 2. 文章分割线保护：Markdown 水平分割线（---）明确区分“对话引子 / 完整文章交付 / 结尾追问”，文章内部整篇聚拢绝不切碎；
 * 3. 分项情报独立：当回复包含明确的编号分项（如 1｜... 2｜... / 1. ... 2. ...）时，开篇导语独立、每个编号分项独立成泡；
 * 4. 散文长文聚拢：无编号分项的连续正文段落全部聚拢在同一个气泡内，杜绝碎片化。
 */
export function splitContentIntoParagraphs(text: string): string[] {
  if (!text || typeof text !== "string") return [text || ""];
  const trimmed = text.trim();
  if (!trimmed) return [text];

  // 1. 显式换气泡标记
  if (trimmed.includes("[BREAK]") || trimmed.includes("|||")) {
    const segments = trimmed
      .split(/\[BREAK\]|`*\|\|\|`*/g)
      .map((s) => s.trim())
      .filter(Boolean);
    if (segments.length > 0) return segments;
  }

  // 2. 独立分割线（--- 或 ***）：分割线隔开的整块文章保持完整，绝不细切
  const dividerParts = trimmed.split(/\n\s*[-*_]{3,}\s*\n/);
  if (dividerParts.length > 1) {
    const bubbles: string[] = [];
    for (const part of dividerParts) {
      const pTrimmed = part.trim();
      if (!pTrimmed) continue;
      bubbles.push(...splitSectionIntoBubbles(pTrimmed, false));
    }
    if (bubbles.length > 1) return bubbles;
  }

  return splitSectionIntoBubbles(trimmed, true);
}

export { isProtectedUploadUrl };

export function ProtectedAttachmentLink({
  url,
  name,
  image,
  className,
}: {
  url: string;
  name: string;
  image: boolean;
  className: string;
}) {
  const isProtected = isProtectedUploadUrl(url);
  const { src: resourceUrl } = useProtectedMediaUrl(url);

  if (image) {
    if (isProtected && !resourceUrl) {
      return (
        <div className={`${className} bg-muted/20 animate-pulse flex items-center justify-center min-w-[100px] min-h-[100px]`}>
          <span className="text-xs text-muted-foreground truncate px-2">{name}</span>
        </div>
      );
    }
    return (
      <a href={resourceUrl || url} target="_blank" rel="noreferrer" title={name} className={className}>
        <img src={resourceUrl || url} alt={name} referrerPolicy="no-referrer" className="max-w-[240px] max-h-[300px] object-cover block" />
      </a>
    );
  }

  return (
    <a href={resourceUrl || url} target="_blank" rel="noreferrer" title={name} className={className}>
      <Paperclip size={14} />
      <span className="max-w-[200px] truncate">{name}</span>
    </a>
  );
}

export const IMAGE_MIME_EXTENSIONS: Record<string, string> = {
  "image/png": "png",
  "image/jpeg": "jpg",
  "image/jpg": "jpg",
  "image/gif": "gif",
  "image/webp": "webp",
  "image/bmp": "bmp",
  "image/svg+xml": "svg",
  "image/heic": "heic",
  "image/heif": "heif",
  "image/tiff": "tiff",
};
export const IMAGE_NAME_RE = /\.(png|jpe?g|gif|webp|bmp|svg|heic|heif|tiff?)$/i;

export function imageExtensionForMime(mime: string): string {
  return IMAGE_MIME_EXTENSIONS[mime.toLowerCase()] || "png";
}

export function isClipboardImageItem(item: DataTransferItem): boolean {
  return item.kind === "file" && (item.type.startsWith("image/") || item.type === "");
}

export function nameClipboardImage(file: File, fallbackType: string): File {
  const mime = file.type || fallbackType || "image/png";
  const hasUsableName = !!file.name && file.name !== "image" && /\.[a-z0-9]+$/i.test(file.name);
  if (hasUsableName && file.type) return file;

  const ext = imageExtensionForMime(mime);
  return new File([file], `pasted-${Date.now()}.${ext}`, {
    type: mime,
    lastModified: file.lastModified || Date.now(),
  });
}

export function compactSessionTabTitle(value: unknown, fallback = DEFAULT_SESSION_TAB_TITLE): string {
  const normalized = typeof value === "string" ? value.replace(/\s+/g, " ").trim() : "";
  if (!normalized) return fallback;
  return normalized.length > SESSION_TAB_TITLE_MAX_LENGTH
    ? `${normalized.slice(0, SESSION_TAB_TITLE_MAX_LENGTH - 1)}...`
    : normalized;
}

export function sessionTabTitle(session: Session): string {
  return compactSessionTabTitle(
    session.metadata?.tabTitle || session.lastMessage?.content,
  );
}

interface ChatWindowProps {
  sessionId: string;
  detailsSplitOpen?: boolean;
  onDetailsSplitOpenChange?: (open: boolean) => void;
  /** Renders a compact chat surface for embedded views. */
  compact?: boolean;
}

export type SharePickerTab = "article" | "miniProgram";

export function makeArticleShare(article: any): ShareRef {
  const desc = article.summary || (article.content ? `${String(article.content).slice(0, 120)}...` : "");
  const sourceName = article.metadata?.agentName || article.agentId || "公众号";
  return {
    type: "article",
    id: article.id,
    title: article.title || "未命名文章",
    description: desc,
    sourceName,
    avatar: article.metadata?.avatar,
    coverImage: article.coverImage,
    url: `/articles?articleId=${encodeURIComponent(article.id)}&embed=1`,
    metadata: {
      agentId: article.agentId,
      agentName: article.metadata?.agentName,
    },
  };
}

export function makeMiniProgramShare(app: any, sessionId: string): ShareRef {
  return {
    type: "miniProgram",
    id: app.id,
    title: app.name || app.id || "未命名小程序",
    description: app.description || "Eden 小程序",
    // author 后端是 dict（{userId,name}），缺省为 {}。只取其中的名字字符串，
    // 否则空对象会被当作 React 子节点渲染，触发 #31（Objects are not valid as a React child）。
    sourceName:
      (typeof app.author === "string" ? app.author : app.author?.name) || "小程序",
    avatar: miniProgramIconSrc(app),
    coverImage: app.coverImage,
    url: `/mp-runner/${encodeURIComponent(sessionId)}/${encodeURIComponent(app.id)}`,
    metadata: {
      version: app.version,
    },
  };
}


export function ShareCard({
  share,
  variant = "bubble",
  onRemove,
  onOpen,
}: {
  share: ShareRef;
  variant?: "bubble" | "pending" | "picker";
  onRemove?: () => void;
  onOpen?: (share: ShareRef) => void;
}) {
  const Icon = share.type === "miniProgram" ? PackageOpen : Newspaper;
  const label = share.type === "miniProgram" ? "小程序" : "公众号";
  const clickable = variant === "bubble" && !!onOpen;

  return (
    <div
      onClick={clickable ? () => onOpen?.(share) : undefined}
      className={`overflow-hidden rounded-xl border bg-card/80 ${variant === "picker"
        ? "w-full border-premium-border/70"
        : variant === "pending"
          ? "w-full max-w-sm border-premium-border/70"
          : "w-[260px] sm:w-[320px] border-border/50 shadow-sm"
        } ${clickable ? "cursor-pointer hover:bg-card hover:border-border transition-colors" : ""}`}
    >
      {share.coverImage && (
        <div className="h-[92px] bg-muted/40 overflow-hidden border-b border-border/40">
          <img src={share.coverImage} alt={share.title} referrerPolicy="no-referrer" className="w-full h-full object-cover" />
        </div>
      )}
      <div className="p-3">
        <div className="flex items-center gap-2 mb-2 text-[11px] text-muted-foreground">
          {share.avatar && /^(https?:|\/|data:image)/.test(share.avatar) ? (
            <img src={share.avatar} alt="" referrerPolicy="no-referrer" className="w-4 h-4 rounded-full object-cover" />
          ) : (
            <Icon size={14} className={share.type === "miniProgram" ? "text-emerald-500" : "text-orange-500"} />
          )}
          <span className="truncate">{share.sourceName || label}</span>
          <span className="ml-auto flex-shrink-0">{label}</span>
          {onRemove && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onRemove();
              }}
              className="text-premium-text-tertiary hover:text-red-500 transition-colors"
              title="移除"
            >
              <X size={13} />
            </button>
          )}
        </div>
        <div className="font-semibold text-[13px] leading-snug text-foreground line-clamp-2">
          {share.title}
        </div>
        {share.description && (
          <div className="mt-1.5 text-[12px] leading-snug text-muted-foreground line-clamp-2">
            {share.description}
          </div>
        )}
      </div>
    </div>
  );
}

export function SharePicker({
  sessionId,
  articles,
  miniPrograms,
  initialTab = "article",
  onSelect,
  onClose,
}: {
  sessionId: string;
  articles: any[];
  miniPrograms: any[];
  initialTab?: SharePickerTab;
  onSelect: (share: ShareRef) => void;
  onClose: () => void;
}) {
  const [activeTab, setActiveTab] = useState<SharePickerTab>(initialTab);
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    wsClient.getArticles(50);
    wsClient.getMiniPrograms();
  }, []);

  useEffect(() => {
    inputRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const articleShares = React.useMemo(
    () => (articles || []).map(makeArticleShare),
    [articles]
  );
  const miniProgramShares = React.useMemo(
    () => (miniPrograms || []).map((app) => makeMiniProgramShare(app, sessionId)),
    [miniPrograms, sessionId]
  );
  const items = activeTab === "article" ? articleShares : miniProgramShares;
  const filtered = React.useMemo(() => {
    const q = query.trim();
    if (!q) return items;
    return items.filter((it) => fuzzyMatchFields([it.title, it.description, it.sourceName], q));
  }, [items, query]);

  return (
    <ModalPortal>
      <div
        className={`fixed inset-0 ${MODAL_LAYER_CLASS} flex items-center justify-center bg-black/40 backdrop-blur-sm animate-in fade-in duration-150`}
        onClick={onClose}
      >
        <div
          className="w-[92vw] max-w-lg max-h-[82vh] flex flex-col rounded-2xl bg-popover border border-premium-border shadow-2xl animate-in zoom-in-95 slide-in-from-bottom-2 duration-200"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="flex items-center justify-between px-4 pt-4 pb-2">
            <div className="flex items-center gap-2">
              <Send className="w-4 h-4 text-primary" />
              <span className="font-semibold text-sm">发送公众号或小程序</span>
            </div>
            <button
              type="button"
              onClick={onClose}
              className="w-7 h-7 rounded-lg flex items-center justify-center text-premium-text-tertiary hover:text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
            >
              <X size={16} />
            </button>
          </div>

          <div className="px-4 pb-3 space-y-3">
            <div className="flex bg-premium-bg-main p-1 rounded-lg border border-premium-border/60">
              {[
                { id: "article" as const, label: "公众号", icon: Newspaper },
                { id: "miniProgram" as const, label: "小程序", icon: PackageOpen },
              ].map(({ id, label, icon: Icon }) => (
                <button
                  key={id}
                  type="button"
                  onClick={() => setActiveTab(id)}
                  className={`flex-1 h-8 rounded-md text-xs font-semibold flex items-center justify-center gap-1.5 transition-colors ${activeTab === id
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                    }`}
                >
                  <Icon size={14} />
                  {label}
                </button>
              ))}
            </div>

            <div className="flex items-center gap-2 px-3 h-9 rounded-lg bg-premium-bg-main border border-premium-border/60 focus-within:border-premium-primary/70 transition-colors">
              <Search size={15} className="text-premium-text-tertiary flex-shrink-0" />
              <input
                ref={inputRef}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={activeTab === "article" ? "搜索公众号文章..." : "搜索小程序..."}
                className="flex-1 bg-transparent border-none outline-none text-sm text-premium-text-primary placeholder:text-premium-text-tertiary/60"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  className="text-premium-text-tertiary hover:text-premium-text-primary"
                >
                  <X size={13} />
                </button>
              )}
            </div>
          </div>

          <div className="flex-1 overflow-y-auto px-3 pb-3 nice-scrollbar">
            {filtered.length === 0 ? (
              <div className="py-16 text-center text-sm text-muted-foreground">
                {activeTab === "article" ? "暂无可发送的公众号文章" : "暂无可发送的小程序"}
              </div>
            ) : (
              <div className="space-y-2">
                {filtered.map((share) => (
                  <button
                    key={`${share.type}-${share.id}`}
                    type="button"
                    onClick={() => onSelect(share)}
                    className="w-full text-left rounded-xl hover:bg-premium-bg-hover transition-colors p-1"
                  >
                    <ShareCard share={share} variant="picker" />
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </ModalPortal>
  );
}

export function MessageHistorySkeleton() {
  return (
    <div className="space-y-4 pt-2" aria-busy="true">
      {[0, 1, 2].map((row) => (
        <div
          key={row}
          className={`flex items-end gap-3 ${row === 1 ? "justify-end" : "justify-start"}`}
        >
          {row !== 1 && <div className="size-9 rounded-md bg-muted/45 animate-pulse" />}
          <div
            className={`h-10 rounded-lg bg-muted/45 animate-pulse ${row === 0 ? "w-[52%]" : row === 1 ? "w-[34%]" : "w-[44%]"
              }`}
          />
          {row === 1 && <div className="size-9 rounded-md bg-muted/45 animate-pulse" />}
        </div>
      ))}
    </div>
  );
}

export const MESSAGE_TIME_SEPARATOR_GAP_MS = 5 * 60 * 1000;

export function formatClock(date: Date): string {
  return date.toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function isSameLocalDate(a: Date, b: Date): boolean {
  return (
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate()
  );
}

export function formatMessageTimeSeparator(timestamp: number): string {
  const date = new Date(timestamp);
  const now = new Date();
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);

  const clock = formatClock(date);
  if (isSameLocalDate(date, now)) return clock;
  if (isSameLocalDate(date, yesterday)) return `昨天 ${clock}`;

  const monthDay = `${date.getMonth() + 1}月${date.getDate()}日`;
  if (date.getFullYear() === now.getFullYear()) return `${monthDay} ${clock}`;
  return `${date.getFullYear()}年${monthDay} ${clock}`;
}

export interface ChatMessageItemProps {
  message: Message;
  index: number;
  previousMessage: Message | null;
  isGroupChat: boolean;
  isCompressedView: boolean;
  isCloudSession: boolean;
  userDisplayName: string;
  userAvatar: string;
  selectedMsgIds: Set<string>;
  selectMode: boolean;
  toggleMsgSelected: (id: string) => void;
  openActionMenu: (id: string, x: number, y: number, sel: string) => void;
  findAgent: (id: string, name?: string) => AgentDefinition | undefined;
  directAgent: AgentDefinition | null;
  setSelectedAgentId: (id: string) => void;
  effectiveWorkingDir?: string;
  miniProgramTextEntities: InlineTextEntity[];
  sessionMembers: AgentDefinition[];
  activeAwaitingToolCallId: string | null;
  handleOpenShare: (share: ShareRef) => void;
  navigate: any;
  longPressTimer: React.MutableRefObject<any>;
  getSelectionWithin: (el: HTMLElement) => string;
  onCancelGeneration?: () => void;
  friendAvatar?: string;
  sessionId?: string;
  session?: Session | null;
  isDirectFriendSession?: boolean;
}

export const ChatMessageItem = React.memo(function ChatMessageItem({
  message,
  index,
  previousMessage,
  sessionId,
  session,
  isGroupChat,
  isDirectFriendSession = false,
  isCompressedView,
  isCloudSession,
  userDisplayName,
  userAvatar,
  selectedMsgIds,
  selectMode,
  toggleMsgSelected,
  openActionMenu,
  findAgent,
  directAgent,
  setSelectedAgentId,
  effectiveWorkingDir,
  miniProgramTextEntities,
  sessionMembers,
  activeAwaitingToolCallId,
  handleOpenShare,
  navigate,
  longPressTimer,
  getSelectionWithin,
  onCancelGeneration,
  friendAvatar,
}: ChatMessageItemProps) {
  const currentUserId = (useAuthStore as any)?.getState()?.user?.id;
  const rawSenderId = message.senderId || (message as any).sender_id;
  const isAi =
    (message as any).isAi === true ||
    message.sender === "agent" ||
    (message as any).sender_type === "agent" ||
    (!message.isUser && message.sender !== "user" && rawSenderId !== "WebUser" && rawSenderId !== currentUserId);
  const isMe = !isAi && (
    (message as any).isMine !== undefined
      ? Boolean((message as any).isMine)
      : (currentUserId && rawSenderId && rawSenderId.startsWith("u_")
        ? rawSenderId === currentUserId
        : Boolean(message.isUser))
  );
  // 核心：在单条消息级别进行平滑流式缓冲，使打字流匀速推进，段落气泡依序生长
  const smoothedContent = useSmoothStreamBuffer(message.content || "", !isMe && !!message.isStreaming);
  const showToolCalls = useUiSettingsStore((s) => s.showToolCalls);
  const showThinking = useUiSettingsStore((s) => s.showThinking);

  const shouldShowTimeSeparator =
    index === 0 ||
    !previousMessage ||
    message.timestamp - previousMessage.timestamp >= MESSAGE_TIME_SEPARATOR_GAP_MS;
  const timeSeparator = shouldShowTimeSeparator ? (
    <div className="flex justify-center py-1.5">
      <span className="text-[11px] font-normal text-muted-foreground/65">
        {formatMessageTimeSeparator(message.timestamp)}
      </span>
    </div>
  ) : null;

  const isRelayPausedNotice =
    (message as any).group_event === "relay_paused" ||
    (message as any).metadata?.group_event === "relay_paused";
  const isSystemNotice = Boolean(
    (message as any).system ||
    message.sender === "system" ||
    message.senderId === "system" ||
    (message as any).search_directive ||
    (message as any).is_system_notice ||
    (message as any).metadata?.is_system_notice
  );

  if (isSystemNotice) {
    return (
      <React.Fragment key={message.id}>
        {timeSeparator}
        <div className="flex justify-center my-1.5">
          <span
            className={`text-[11px] rounded-md px-2.5 py-1 max-w-[82%] text-center ${
              isRelayPausedNotice
                ? "text-amber-700 dark:text-amber-300 bg-amber-500/10 border border-amber-500/25"
                : "text-muted-foreground bg-muted/35"
            }`}
          >
            {message.content}
          </span>
        </div>
      </React.Fragment>
    );
  }

  const attachments = getMessageAttachments(message);
  const rawText = !isMe && message.isStreaming ? smoothedContent : (message.content || "");
  let inlineReasoning: string | undefined = undefined;
  let bodyText = rawText;
  if (!isMe && bodyText) {
    const thinkMatch = bodyText.match(/<think>([\s\S]*?)(?:<\/think>|$)/i);
    if (thinkMatch) {
      inlineReasoning = thinkMatch[1].trim();
      bodyText = bodyText.replace(/<think>[\s\S]*?(?:<\/think>|$)/gi, "").replace(/<\/think>/gi, "").trim();
    } else if (bodyText.includes("</think>")) {
      bodyText = bodyText.replace(/<\/think>/gi, "").trim();
    }
  }
  const effectiveReasoning = message.reasoning || inlineReasoning;
  const hasText = !isMe ? !!(bodyText && bodyText.trim()) : !!(rawText && rawText.trim());
  const favorite: FavoriteRef | undefined = (message as any).favorite;
  const share: ShareRef | undefined = (message as any).share;
  const quote: { senderName?: string; content?: string } | undefined = (message as any).quote;
  const redPacket: RedPacketInfo | undefined = (message as any).redPacket;
  const isSilence = isSilenceMarker(bodyText, { partial: !!message.isStreaming });
  const hasAgentAction = !isMe && !!(
    message.isStreaming ||
    message.isUsingTool ||
    (effectiveReasoning && effectiveReasoning.trim()) ||
    (message.toolCalls && message.toolCalls.length > 0) ||
    (message.toolResults && message.toolResults.length > 0) ||
    (message as any).awaitingUserQuestion
  );
  const showTextBubble = !redPacket && !isSilence && (hasText || hasAgentAction || (attachments.length === 0 && !favorite && !share && isMe));

  const senderAgent = !isMe
    ? (findAgent(message.senderId || message.sender, message.senderName) ||
      (sessionMembers || []).find((m: any) => m && (m.id === message.senderId || m.id === message.sender || m.name === message.senderName)))
    : null;
  const messageAgent = senderAgent || (!isGroupChat ? directAgent : null);
  const matchedMember = (sessionMembers || []).find(
    (m: any) => m && (m.id === message.senderId || m.id === message.sender || m.name === (messageAgent?.name || message.senderName))
  );
  const baseDisplayName = messageAgent?.name || message.senderName;
  const displayName = isGroupChat && matchedMember && matchedMember.type === "agent" && (matchedMember as any).displayName
    ? (matchedMember as any).displayName
    : baseDisplayName;
  const isHumanFriend = !isMe && !messageAgent && (
    (rawSenderId && rawSenderId.startsWith("u_")) ||
    isDirectFriendSession ||
    Boolean(friendAvatar)
  );
  const rawDisplayAvatar = (message as any).senderAvatar || (message as any).sender_avatar || messageAgent?.avatar || friendAvatar;
  const friendSeed = rawSenderId || (session as any)?.metadata?.friend_user_id || displayName;
  const defaultFallbackAvatar = getDefaultUserAvatar(friendSeed);
  const resolvedAvatar = resolveUserAvatarUrl(rawDisplayAvatar);
  const displayAvatar = resolvedAvatar || (isHumanFriend ? defaultFallbackAvatar : "");

  const myAvatarSrc = (message as any).senderAvatar || (message as any).sender_avatar || userAvatar;
  const avatarEl = (
    <div className="flex-shrink-0 mt-0.5">
      {isMe ? (
        <UserAvatar
          avatar={myAvatarSrc}
          name={userDisplayName}
          userId={currentUserId}
          size={36}
        />
      ) : isHumanFriend ? (
        <UserAvatar
          avatar={displayAvatar}
          name={displayName || "好友"}
          userId={rawSenderId || (session as any)?.metadata?.friend_user_id}
          size={36}
        />
      ) : (
        <div
          onClick={() => messageAgent?.id && setSelectedAgentId(messageAgent.id)}
          className={`size-9 rounded-md overflow-hidden bg-muted/20 transition-opacity hover:opacity-85 ${messageAgent?.id ? "cursor-pointer" : ""}`}
        >
          <AgentAvatar
            agentId={messageAgent?.id || message.senderId || message.sender}
            agentType={messageAgent?.type}
            avatar={displayAvatar}
            name={displayName}
            url={messageAgent?.metadata?.url}
            size={36}
            imageClassName="w-full h-full object-cover"
            textClassName="w-full h-full flex items-center justify-center text-sm text-premium-text-secondary font-medium"
          />
        </div>
      )}
    </div>
  );

  const bubbles: React.ReactNode[] = [];
  attachments.forEach((att, i) => {
    const url = attachmentResourceUrl(att);
    const name = String(att.name || "附件");
    const image = isImageAttachment(att);
    if (!url) {
      bubbles.push(
        <div
          key={`attachment-${message.id}-${i}`}
          className={`flex items-center gap-1.5 px-3.5 py-2 rounded-md text-sm font-medium shadow-sm ${isMe
            ? "user-msg-bubble bg-primary text-primary-foreground"
            : "ai-msg-bubble text-foreground"
            }`}
        >
          <Paperclip size={14} />
          <span className="max-w-[200px] truncate">{name}</span>
        </div>
      );
      return;
    }
    bubbles.push(
      image ? (
        <ProtectedAttachmentLink
          key={`attachment-${message.id}-${i}`}
          url={url}
          name={name}
          image
          className="block rounded-md overflow-hidden shadow-sm max-w-[240px] hover:opacity-95 transition-opacity"
        />
      ) : (
        <ProtectedAttachmentLink
          key={`attachment-${message.id}-${i}`}
          url={url}
          name={name}
          image={false}
          className={`flex items-center gap-1.5 px-3.5 py-2 rounded-md text-sm font-medium shadow-sm transition-opacity hover:opacity-90 ${isMe
            ? "user-msg-bubble bg-primary text-primary-foreground"
            : "ai-msg-bubble text-foreground"
            }`}
        />
      )
    );
  });

  if (favorite && (favorite.items?.length || 0) > 0) {
    bubbles.push(<FavoriteCard key="fav-card" favorite={favorite} variant="bubble" />);
  }
  if (share && share.id && share.title) {
    bubbles.push(<ShareCard key="share-card" share={share} variant="bubble" onOpen={handleOpenShare} />);
  }
  if (redPacket && redPacket.id) {
    bubbles.push(
      <RedPacketCard
        key="redpacket-card"
        redPacket={redPacket}
        messageId={message.id}
        sessionId={sessionId}
      />
    );
  }

  const isTokenExhausted = isTokenExhaustedMessage(message);

  if (isTokenExhausted) {
    bubbles.push(
      <TokenExhaustedCard key="token-exhausted" content={message.content} />
    );
  } else {
    if (showTextBubble) {
      const textSegments = !isMe
        ? splitContentIntoParagraphs(bodyText)
        : [rawText];

      textSegments.forEach((segmentContent, segIdx) => {
        const isFirstSegment = segIdx === 0;
        const isLastSegment = segIdx === textSegments.length - 1;
        const trimmedSeg = (segmentContent || "").trim();
        const hasReasoning = isFirstSegment && !!(effectiveReasoning && effectiveReasoning.trim());
        const hasToolData = isFirstSegment && !!((message.toolCalls && message.toolCalls.length > 0) || (message.toolResults && message.toolResults.length > 0));
        const isToolActive = isFirstSegment && Boolean(message.isUsingTool);
        const hasVisibleProcess = isToolActive || (hasReasoning && showThinking) || (hasToolData && (showToolCalls || isToolActive));
        const hasAwaiting = isLastSegment && (message as any).awaitingUserQuestion?.toolCallId === activeAwaitingToolCallId;

        // 没有任何文本且没有可见工具、思考或待提问交互时，严禁渲染空白气泡
        if (!trimmedSeg && !hasVisibleProcess && !hasAwaiting) {
          return;
        }

        const isOnlyProcessTrace = !isMe && !trimmedSeg && hasVisibleProcess && !hasAwaiting;

        bubbles.push(
          <div
            key={`text-seg-${segIdx}`}
            className={`text-sm leading-normal relative transition-colors duration-150 group break-words min-w-0 max-w-full overflow-visible ${isMe
              ? "user-msg-bubble bg-primary text-primary-foreground rounded-lg px-3.5 py-2 sm:px-4 sm:py-2.5"
              : isOnlyProcessTrace
                ? "py-0.5 text-foreground"
                : `ai-msg-bubble text-foreground rounded-xl px-3.5 py-2 sm:px-4 sm:py-2.5 ${isCompressedView ? "w-full [&::after]:hidden" : ""}`
              }`}
          >
            <MessageContent
              content={segmentContent}
              reasoning={isFirstSegment ? effectiveReasoning : undefined}
              isStreaming={isLastSegment ? message.isStreaming : false}
              isUsingTool={isFirstSegment ? message.isUsingTool : false}
              toolCalls={isFirstSegment ? message.toolCalls : undefined}
              toolResults={isFirstSegment ? message.toolResults : undefined}
              awaitingUserQuestion={
                isLastSegment &&
                  (message as any).awaitingUserQuestion?.toolCallId === activeAwaitingToolCallId
                  ? (message as any).awaitingUserQuestion
                  : undefined
              }
              variant={isMe ? "user" : "agent"}
              resolveBaseDir={effectiveWorkingDir}
              inlineTextEntities={miniProgramTextEntities}
              mentionLabels={[
                ...sessionMembers.map((agent) => agent.name),
                ...sessionMembers.filter((agent: any) => agent.displayName).map((agent: any) => agent.displayName),
              ]}
              onCancel={onCancelGeneration}
            />
          </div>
        );
      });
    }
  }

  return (
    <React.Fragment key={message.id}>
      {timeSeparator}
      {bubbles.map((bubble, bi) => {
        const isFirstRow = bi === 0;
        const isLastRow = bi === bubbles.length - 1;
        const isSelected = selectedMsgIds.has(message.id);
        return (
          <div
            key={`${message.id}-${bi}`}
            onContextMenu={(e) => {
              if (message.isStreaming || selectMode) return;
              e.preventDefault();
              const sel = getSelectionWithin(e.currentTarget as HTMLElement);
              openActionMenu(message.id, e.clientX, e.clientY, sel);
            }}
            onTouchStart={(e) => {
              if (message.isStreaming || selectMode) return;
              const t = e.touches[0];
              const cx = t.clientX, cy = t.clientY;
              const el = e.currentTarget as HTMLElement;
              if (longPressTimer.current) clearTimeout(longPressTimer.current);
              longPressTimer.current = setTimeout(
                () => openActionMenu(message.id, cx, cy, getSelectionWithin(el)),
                500,
              );
            }}
            onTouchEnd={() => {
              if (longPressTimer.current) clearTimeout(longPressTimer.current);
            }}
            onTouchMove={() => {
              if (longPressTimer.current) clearTimeout(longPressTimer.current);
            }}
            onClick={selectMode ? () => toggleMsgSelected(message.id) : undefined}
            style={{
              animationDelay: message.isStreaming ? "0ms" : `${bi * 120}ms`,
              animationFillMode: "backwards",
            }}
            className={`flex w-full ${message.isStreaming ? "animate-in fade-in duration-200" : "animate-in fade-in slide-in-from-bottom-2 duration-300 ease-out"} ${selectMode
              ? `items-center gap-2 sm:gap-3 cursor-pointer rounded-xl px-1 py-0.5 transition-colors ${isSelected ? "bg-primary/5" : "hover:bg-muted/30"}`
              : ""
              }`}
          >
            {selectMode && (
              <div className="flex-shrink-0">
                <div
                  className={`w-5 h-5 rounded-full border-2 flex items-center justify-center transition-all ${isSelected
                    ? "bg-primary border-primary"
                    : "border-premium-border bg-premium-bg-main"
                    }`}
                >
                  {isSelected && <Check size={12} className="text-primary-foreground" strokeWidth={3} />}
                </div>
              </div>
            )}
            <div className={`flex flex-1 min-w-0 ${isMe ? "justify-end" : "justify-start"} ${selectMode ? "pointer-events-none" : ""}`}>
              {!isMe && isCompressedView ? (
                <div className="flex flex-col w-full min-w-0">
                  {isFirstRow && (
                    <div className="flex items-center gap-2 mb-1.5 ml-0.5">
                      <div
                        onClick={() => messageAgent?.id && setSelectedAgentId(messageAgent.id)}
                        className={`size-6 rounded-md overflow-hidden bg-muted/20 transition-opacity hover:opacity-85 ${messageAgent?.id ? "cursor-pointer" : ""}`}
                      >
                        <AgentAvatar
                          agentId={messageAgent?.id || message.senderId || message.sender}
                          agentType={messageAgent?.type}
                          avatar={messageAgent?.avatar}
                          name={displayName}
                          url={messageAgent?.metadata?.url}
                          size={24}
                          imageClassName="w-full h-full object-cover"
                          textClassName="w-full h-full flex items-center justify-center text-xs text-premium-text-secondary font-medium"
                        />
                      </div>
                      {isGroupChat && displayName && (
                        <div className="text-[12px] font-medium text-premium-text-secondary">
                          {displayName}
                        </div>
                      )}
                    </div>
                  )}

                  <div className="w-full min-w-0 overflow-visible">
                    {bubble}
                  </div>

                  {isLastRow && quote && (quote.content || "").trim() && (
                    <div
                      className="text-xs text-premium-text-tertiary mt-1 px-1 max-w-[280px] truncate text-left"
                      title={`${quote.senderName || "对方"}：${quote.content}`}
                    >
                      <span className="opacity-80">{quote.senderName || "对方"}：</span>
                      {(quote.content || "").replace(/\s+/g, " ").trim()}
                    </div>
                  )}
                </div>
              ) : (
                <div
                  className={`flex min-w-0 ${isCompressedView ? "max-w-[90%]" : "max-w-[92%] sm:max-w-[82%]"} ${isMe ? "flex-row-reverse" : "flex-row"} gap-2.5 sm:gap-3`}
                >
                  {avatarEl}

                  <div className={`flex flex-col ${isMe ? "items-end" : "items-start"} min-w-0 overflow-visible`}>
                    {isFirstRow && !isMe && isGroupChat && displayName && (
                      <div className="text-[11px] font-normal text-premium-text-tertiary mb-1 ml-0.5 flex items-center gap-1">
                        <span>{displayName}</span>
                        {isCloudSession && (messageAgent?.type === "eden" || messageAgent?.id?.toLowerCase().startsWith("eden@") || displayName.toLowerCase() === "eden") && (
                          <span title="云端模式" className="inline-flex">
                            <Cloud size={11} className="text-sky-400 fill-white drop-shadow-[0_1px_1px_rgba(0,0,0,0.1)] shrink-0" />
                          </span>
                        )}
                      </div>
                    )}

                    {bubble}

                    {isLastRow && quote && (quote.content || "").trim() && (
                      <div
                        className={`text-xs text-premium-text-tertiary mt-1 px-1 max-w-[280px] truncate ${isMe ? "text-right" : "text-left"}`}
                        title={`${quote.senderName || "对方"}：${quote.content}`}
                      >
                        <span className="opacity-80">{quote.senderName || "对方"}：</span>
                        {(quote.content || "").replace(/\s+/g, " ").trim()}
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        );
      })}
    </React.Fragment>
  );
});
