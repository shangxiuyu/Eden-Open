/**
 * [INPUT]: 依赖 @/components/ui/card、button，framer-motion、@/lib/motion、lucide-react
 * [OUTPUT]: 对外提供 TimelinePage 页面组件
 * [POS]: pages/ 的时间线页面，展示 Agent 从互联网学习的内容
 * [PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
 */

import { useState, useEffect, useMemo, useRef, useLayoutEffect, useCallback } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ModalPortal } from "@/components/ui/ModalPortal";
import { pageTransition, fadeInUp, staggerContainer, scaleIn } from "@/lib/motion";
import { useNavigate, useSearchParams, useLocation } from "react-router-dom";
import {
  isRenderableImageSrc,
  isImageSnapshot,
  collectFavoriteItemImages,
  collectFavoriteImages,
} from "~/utils/favoriteImageUtils";
import {
  Globe,
  ExternalLink,
  ThumbsUp,
  MessageCircle,
  Share2,
  Bookmark,
  X,
  Send,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  Plus,
  Trash2,
  Paperclip,
  Image,
  Brain,
  Wrench,
  Cable,
  ScanLine,
  Aperture,
  Search,
  Music,
  Eye,
  Star,
  Users,
  ChevronDown,
  Loader2,
  Quote,
  ContactRound,
  BookmarkPlus,
  Check,
  Pencil,
  Layers,
  Link2,
  FileText,
  MessageSquare,
} from "lucide-react";
import { MarkdownView } from "@/components/common/MarkdownView";
import { SearchField } from "@/components/common/SearchField";
import { MobileBackButton } from "@/components/common/MobileBackButton";
import { MobileIconButton } from "@/components/common/MobileIconButton";
import { MobilePageHeader } from "@/components/common/MobilePageHeader";
import { MobileSearchButton } from "@/components/common/MobileSearchButton";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import { OfficialAccountPage } from "@/components/features/OfficialAccountPage";
import { MiniProgramsTabPane } from "@/components/features/MiniProgramsTabPane";
import { ModelsContent } from "../ModelsPage";
import { SkillsContent } from "../SkillsConfigPage";
import { McpsContent } from "../McpsPage";
import { useThemeStore } from "@/store/themeStore";
import { useEdenStore } from "@/store/useEdenStore";
import { useAuthStore } from "@/store/authStore";
import { fetchFavorites } from "@/services/api/favorites";
import { wsClient } from "@/utils/WebSocketClient";
import { cn } from "@/lib/utils";
import { FAVORITES_CONTACT_ID, FAVORITES_CONTACT_KIND } from "@/constants/favoritesContact";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  getStoredMomentsBackground,
  pickRandomMomentsBackground,
  storeMomentsBackground,
} from "@/utils/momentsBackgrounds";


export function useMediaQuery(query) {
  const [matches, setMatches] = useState(() => {
    if (typeof window === "undefined") return false;
    return window.matchMedia(query).matches;
  });

  useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const media = window.matchMedia(query);
    const update = () => setMatches(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [query]);

  return matches;
}

/**
 * 发现页图标块：无底色，图标本身用品牌色描边，
 * 去掉彩色圆角块底，视觉更轻。
 */
export function IconTile({ icon: Icon, color, size = 28, className = "" }) {
  const glyph = Math.round(size * 0.78);
  return (
    <div
      className={cn("flex items-center justify-center flex-shrink-0", className)}
      style={{ width: size, height: size }}
    >
      <Icon style={{ width: glyph, height: glyph, color }} strokeWidth={2.2} />
    </div>
  );
}

// 公粽号 icon：更具象的粽子线描，随 currentColor 变色。
// 保持单色 SVG，兼容侧栏 active 变色和移动端 IconTile 尺寸控制。
export function ZongziIcon({ strokeWidth = 1.75, ...props }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      xmlns="http://www.w3.org/2000/svg"
      {...props}
    >
      <path d="M12 3.25 20.2 18.1c.55 1-.18 2.15-1.32 2.15H5.12c-1.14 0-1.87-1.15-1.32-2.15L12 3.25Z" />
      <path d="M12 3.25v17" />
      <path d="M5.15 16.1c2.3-3.65 5.06-6.42 8.27-8.32" />
      <path d="M18.85 16.1c-2.3-3.65-5.06-6.42-8.27-8.32" />
      <path d="M6.45 18.55c3.3-1.08 7.8-1.08 11.1 0" />
      <path d="M8.45 12.95h7.1" />
      <path d="M10.15 10.35c.6.5 1.22.75 1.85.75s1.25-.25 1.85-.75" />
    </svg>
  );
}

export function ColorZongziIcon({ style, className }) {
  return (
    <svg
      viewBox="0 0 24 24"
      style={style}
      className={className}
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
    >
      <path
        d="M12 3.25 20.2 18.1c.55 1-.18 2.15-1.32 2.15H5.12c-1.14 0-1.87-1.15-1.32-2.15L12 3.25Z"
        fill="#EDF5DE"
        stroke={DISCOVERY_ICON_COLORS.articles}
        strokeWidth="1.35"
        strokeLinejoin="round"
      />
      <path d="M12 3.65v16.25" stroke="#477E53" strokeWidth="1.2" strokeLinecap="round" />
      <path d="M5.35 16.15c2.15-3.45 4.85-6.16 8.1-8.14" stroke="#477E53" strokeWidth="1.15" strokeLinecap="round" />
      <path d="M18.65 16.15c-2.15-3.45-4.85-6.16-8.1-8.14" stroke={DISCOVERY_ICON_COLORS.articles} strokeWidth="1.15" strokeLinecap="round" />
      <path d="M6.35 18.45c3.35-1.05 7.95-1.05 11.3 0" stroke="#91B57E" strokeWidth="1.1" strokeLinecap="round" />
      <path d="M8.3 12.9h7.4" stroke="#91B57E" strokeWidth="1.1" strokeLinecap="round" />
      <path d="M10.2 10.35c.58.46 1.18.7 1.8.7s1.22-.24 1.8-.7" stroke="#91B57E" strokeWidth="1.05" strokeLinecap="round" />
      <circle cx="12" cy="14.95" r="0.75" fill="#F7FAEF" />
    </svg>
  );
}

export function OrangeSliceIcon({ style, className }) {
  return (
    <svg
      viewBox="0 0 24 24"
      style={style}
      className={className}
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="10.6" fill="#FFF0D8" />
      <circle cx="12" cy="12" r="10.6" fill="none" stroke="#C9823C" strokeWidth="1" />
      <circle cx="12" cy="12" r="8.25" fill={DISCOVERY_ICON_COLORS.miniprograms} />
      <g stroke="#FFF0D8" strokeWidth="1.25" strokeLinecap="round">
        <line x1="3.75" y1="12" x2="20.25" y2="12" />
        <line x1="12" y1="3.75" x2="12" y2="20.25" />
        <line x1="6.16" y1="6.16" x2="17.84" y2="17.84" />
        <line x1="6.16" y1="17.84" x2="17.84" y2="6.16" />
      </g>
      <circle cx="12" cy="12" r="1" fill="#FFF0D8" />
    </svg>
  );
}

/**
 * 能力面板容器：在发现页右侧内嵌渲染 模型/技能/MCP 内容（复用各自的
 * Content 组件），移动端补一个返回头，交互与 公众号/收藏/搜一搜 一致。
 */
export function CapabilityPanel({ title, isMobile, onBack, right, children }) {
  if (isMobile) {
    return (
      <MobileSubpageShell title={title} onBack={onBack} right={right}>
        <div className="px-4 py-4">{children}</div>
      </MobileSubpageShell>
    );
  }

  return (
    <div className="absolute inset-0 bg-background z-20 rounded-xl overflow-hidden flex flex-col">
      <div className="flex-1 overflow-y-auto px-5 md:px-6 nice-scrollbar">{children}</div>
    </div>
  );
}

export function MobileSubpageHeader({ title, subtitle, onBack, right }) {
  return (
    <MobilePageHeader
      fixed
      title={title}
      subtitle={subtitle}
      onBack={onBack}
      backLabel="返回发现"
      right={right}
      className="h-[calc(72px+env(safe-area-inset-top))]"
    />
  );
}

export function MobileSubpageShell({ title, subtitle, onBack, right, children, contentClassName = "", hideHeader = false }) {
  return (
    <div className="fixed inset-0 z-[70] overflow-hidden bg-background md:absolute md:rounded-xl">
      {!hideHeader && (
        <MobileSubpageHeader title={title} subtitle={subtitle} onBack={onBack} right={right} />
      )}
      <div
        className={cn(
          "absolute inset-x-0 bottom-0 overflow-y-auto nice-scrollbar",
          hideHeader ? "top-0" : "top-[calc(72px+env(safe-area-inset-top))]",
          contentClassName,
        )}
      >
        {children}
      </div>
    </div>
  );
}


export const DISCOVERY_ICON_COLORS = {
  moments: "#3FA66A",
  articles: "#579866",
  favorites: "#D4A33B",
  models: "#747CC8",
  skills: "#8B72BB",
  mcps: "#9870BD",
  search: "#4E86C6",
  scan: "#44A6B5",
  miniprograms: "#D98B3A",
};

export const getWeChatColors = (theme) => {
  if (theme === "light") {
    return {
      bg: "#ededed",
      sectionBg: "#ededed",
      card: "#ffffff",
      border: "#e5e5e5",
      text: "#000000",
      textMuted: "#7f7f7f",
      headerBg: "#ededed",
      headerText: "#000000",
      activeBg: "#d9d9d9",
    };
  } else if (theme === "dark") {
    return {
      bg: "#111111",
      sectionBg: "#111111",
      card: "#191919",
      border: "#252525",
      text: "#ffffff",
      textMuted: "#7f7f7f",
      headerBg: "#111111",
      headerText: "#ffffff",
      activeBg: "#2c2c2c",
    };
  } else if (theme === "burgundy") {
    return {
      bg: "#ffffff",
      sectionBg: "#fbf3f3",
      card: "#ffffff",
      border: "#ebd3d4",
      text: "#1f1a1a",
      textMuted: "#a37c7e",
      headerBg: "#ffffff",
      headerText: "#1f1a1a",
      activeBg: "#f5dada",
    };
  } else if (theme === "sage") {
    return {
      bg: "#ffffff",
      sectionBg: "#f3f8f5",
      card: "#ffffff",
      border: "#dae5e0",
      text: "#1f1a1a",
      textMuted: "#6b8277",
      headerBg: "#ffffff",
      headerText: "#1f1a1a",
      activeBg: "#e2ece7",
    };
  } else if (theme === "indigo") {
    return {
      bg: "#ffffff",
      sectionBg: "#f3f7fc",
      card: "#ffffff",
      border: "#d3dfed",
      text: "#1f1a1a",
      textMuted: "#536d8f",
      headerBg: "#ffffff",
      headerText: "#1f1a1a",
      activeBg: "#dce5f0",
    };
  } else if (theme === "caramel") {
    return {
      bg: "#ffffff",
      sectionBg: "#fbf5ee",
      card: "#ffffff",
      border: "#ebdcc9",
      text: "#1f1a1a",
      textMuted: "#a3866f",
      headerBg: "#ffffff",
      headerText: "#1f1a1a",
      activeBg: "#f5eada",
    };
  } else if (theme === "rose" || theme === "azure" || theme === "terracotta") {
    return {
      bg: "#ffffff",
      sectionBg: "#fdf6f8",
      card: "#ffffff",
      border: "#f2d2de",
      text: "#20141a",
      textMuted: "#8a6174",
      headerBg: "#ffffff",
      headerText: "#20141a",
      activeBg: "#fae5ed",
    };
  } else if (theme === "lavender") {
    return {
      bg: "#ffffff",
      sectionBg: "#f7f3fb",
      card: "#ffffff",
      border: "#e2dce8",
      text: "#1f1a1a",
      textMuted: "#877699",
      headerBg: "#ffffff",
      headerText: "#1f1a1a",
      activeBg: "#eeeaf2",
    };
  } else if (theme === "teal") {
    return {
      bg: "#ffffff",
      sectionBg: "#f2f8f7",
      card: "#ffffff",
      border: "#cde2e0",
      text: "#142020",
      textMuted: "#5d8583",
      headerBg: "#ffffff",
      headerText: "#142020",
      activeBg: "#d8ecea",
    };
  } else if (theme.startsWith("dark-")) {
    const darkPalettes = {
      "dark-burgundy": { border: "#3d2a2d", activeBg: "#382427", textMuted: "#b38e91" },
      "dark-sage": { border: "#2c4238", activeBg: "#23362d", textMuted: "#8aa89b" },
      "dark-indigo": { border: "#293a5a", activeBg: "#23314d", textMuted: "#889ec2" },
      "dark-caramel": { border: "#3d3025", activeBg: "#382c20", textMuted: "#b89c84" },
      "dark-lavender": { border: "#3b2a4a", activeBg: "#352640", textMuted: "#a694b8" },
      "dark-rose": { border: "#422633", activeBg: "#3b202c", textMuted: "#bf889e" },
      "dark-azure": { border: "#422633", activeBg: "#3b202c", textMuted: "#bf889e" },
      "dark-terracotta": { border: "#422633", activeBg: "#3b202c", textMuted: "#bf889e" },
      "dark-teal": { border: "#284240", activeBg: "#1e3332", textMuted: "#7ba3a0" },
    };
    const p = darkPalettes[theme] || { border: "#252525", activeBg: "#2c2c2c", textMuted: "#7f7f7f" };
    return {
      bg: "var(--color-background, #111111)",
      sectionBg: "var(--color-background, #111111)",
      card: "var(--color-card, #191919)",
      border: p.border,
      text: "#ffffff",
      textMuted: p.textMuted,
      headerBg: "var(--color-background, #111111)",
      headerText: "#ffffff",
      activeBg: p.activeBg,
    };
  } else {
    // dark theme default
    return {
      bg: "#111111",
      sectionBg: "#111111",
      card: "#191919",
      border: "#252525",
      text: "#ffffff",
      textMuted: "#7f7f7f",
      headerBg: "#111111",
      headerText: "#ffffff",
      activeBg: "#2c2c2c",
    };
  }
};

/** 收藏消息头像：已识别品牌优先使用标准 SVG。 */
export function FavoriteItemAvatar({ agentId, avatar, name }) {
  return (
    <div className="w-8 h-8 rounded-lg overflow-hidden bg-muted/40 border border-border/40 flex items-center justify-center flex-shrink-0">
      <AgentAvatar
        agentId={agentId}
        avatar={avatar}
        name={name}
        size={32}
        imageClassName="w-full h-full object-cover"
        brandClassName="p-1"
        textClassName={avatar && avatar.length <= 2 ? "text-lg" : "text-xs font-bold text-muted-foreground"}
      />
    </div>
  );
}

export function formatFavoriteDate(ms) {
  if (!ms) return "";
  const d = new Date(ms);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

export function formatFavoriteDateTime(ms) {
  if (!ms) return "";
  const d = new Date(ms);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function extractFavoriteTitle(text, fallback = "新收藏") {
  const raw = String(text || "")
    .replace(/\r/g, "")
    .trim();
  if (!raw) return fallback;

  const firstLine = raw.split(/\n+/)[0].trim();
  let title = firstLine || raw;
  const breakMatchers = [
    title.indexOf("。"),
    title.indexOf("！"),
    title.indexOf("？"),
    title.indexOf("!"),
    title.indexOf("?"),
    title.indexOf("..."),
    title.indexOf(". "),
  ].filter((idx) => idx >= 0);
  if (breakMatchers.length > 0) {
    const cut = Math.min(...breakMatchers);
    title = title.slice(0, cut + (title.slice(cut, cut + 3) === "..." ? 3 : 1)).trim();
  }
  if (title.length > 28) title = `${title.slice(0, 28).trimEnd()}...`;
  return title || fallback;
}

export function normalizeFavoriteTitle(title) {
  return String(title || "")
    .replace(/^\s*#{1,6}\s*/, "")
    .trim();
}

export function stripLeadingDuplicateHeading(content, title) {
  const text = String(content || "").replace(/^\uFEFF/, "").replace(/\r/g, "");
  const normalizedTitle = normalizeFavoriteTitle(title);
  if (!text || !normalizedTitle) return text;

  const lines = text.split("\n");
  while (lines.length > 0 && !lines[0].trim()) {
    lines.shift();
  }
  if (lines.length === 0) return text;

  const firstLine = lines[0].trim();
  const headingMatch = firstLine.match(/^#{1,6}\s*(.+?)\s*$/);
  if (!headingMatch) return text;

  const firstHeading = normalizeFavoriteTitle(headingMatch[1]);
  if (firstHeading !== normalizedTitle) return text;

  lines.shift();
  while (lines.length > 0 && !lines[0].trim()) {
    lines.shift();
  }
  return lines.join("\n").trimStart();
}

export function isLikelyImageFile(file) {
  const type = String(file?.type || "").toLowerCase();
  return type.startsWith("image/") || isImageFilename(file?.name || file?.path);
}

export function isImageFilename(value) {
  return /\.(png|jpe?g|gif|webp|bmp|svg|avif|heic|heif|tiff?)$/i.test(String(value || "").trim());
}

export function favoriteTagTone(tag) {
  const value = String(tag || "").trim().toLowerCase();
  if (value === "图片" || value === "image") return "favorite-tag-image";
  if (value === "聊天" || value === "chat") return "favorite-tag-chat";
  if (value === "链接" || value === "link") return "favorite-tag-link";
  if (value === "文件" || value === "file") return "favorite-tag-file";
  const tones = ["favorite-tag-rose", "favorite-tag-teal", "favorite-tag-orange"];
  // Simple char-code sum without Array.from allocation
  let hash = 0;
  for (let i = 0; i < value.length; i++) hash += value.charCodeAt(i);
  return tones[hash % tones.length];
}

export const FAVORITE_FILTER_TABS = [
  { id: "all", label: "全部", icon: Layers },
  { id: "image", label: "图片", icon: Image },
  { id: "link", label: "链接", icon: Link2 },
  { id: "text", label: "文本", icon: FileText },
  { id: "chat", label: "聊天", icon: MessageSquare },
  { id: "file", label: "文件", icon: Paperclip },
];

export function getFavoriteClassification(fav) {
  const items = Array.isArray(fav?.items) ? fav.items : [];
  const previewImages = collectFavoriteImages(fav);
  const rawKind = String(fav?.kind || items[0]?.kind || "").trim().toLowerCase();
  const itemContent = String(items[0]?.content || "").trim();
  const files = [
    ...(Array.isArray(fav?.files) ? fav.files : []),
    ...(Array.isArray(items[0]?.files) ? items[0].files : []),
  ];
  const imageFileNames = files
    .map((file) => String(file?.name || file?.path || "").trim())
    .filter(Boolean);
  const imageOnly = rawKind === "image" || (
    previewImages.length > 0 &&
    items.length <= 1 &&
    (!itemContent || imageFileNames.includes(itemContent))
  ) || (
    items.length <= 1 &&
    isImageFilename(itemContent) &&
    (items[0]?.senderName === "图片" || isImageFilename(fav?.title))
  );

  const tags = [
    ...(Array.isArray(fav?.tags) ? fav.tags : []),
    ...(Array.isArray(items[0]?.tags) ? items[0].tags : []),
    fav?.source,
    items[0]?.source,
  ].map((t) => String(t || "").trim().toLowerCase()).filter(Boolean);

  const isUrl = Boolean(
    fav?.url ||
    rawKind === "link" ||
    items.some((it) => it.kind === "link" || it.url) ||
    tags.some((t) => t === "链接" || t === "link") ||
    /^(https?:\/\/|www\.)\S+/i.test(String(fav?.title || "").trim()) ||
    /^(https?:\/\/|www\.)\S+/i.test(String(fav?.summary || "").trim()) ||
    /^(https?:\/\/|www\.)\S+/i.test(itemContent)
  );

  const isImage = imageOnly || rawKind === "image" || previewImages.length > 0 || files.some(isLikelyImageFile) || tags.some((t) => t === "图片" || t === "image");

  const isChat = rawKind === "chat" || items.length > 1 || tags.some((t) => t === "聊天" || t === "chat" || t === "聊天记录");

  const hasNonImageFiles = files.some((f) => !isLikelyImageFile(f));
  const isFile = rawKind === "file" || hasNonImageFiles || (files.length > 0 && !imageOnly) || tags.some((t) => t === "文件" || t === "file" || t === "附件");

  const isText = rawKind === "text" || tags.some((t) => t === "文本" || t === "text") || (!isImage && !isUrl && !isChat && !isFile);

  return {
    isImage,
    isUrl,
    isChat,
    isFile,
    isText,
  };
}

export function matchesFavoriteFilter(fav, filterId) {
  if (!filterId || filterId === "all") return true;
  const c = getFavoriteClassification(fav);
  if (filterId === "image") return c.isImage;
  if (filterId === "link") return c.isUrl;
  if (filterId === "text") return c.isText;
  if (filterId === "chat") return c.isChat;
  if (filterId === "file") return c.isFile;
  return true;
}

export function buildFavoriteDraft(source) {
  const text = String(source?.text || "").trim();
  const files = Array.isArray(source?.files) ? source.files : [];
  const images = Array.isArray(source?.images)
    ? source.images
    : files
      .filter((file) =>
        String(file?.encoding || "").toLowerCase() === "base64" &&
        (String(file?.type || "").startsWith("image/") || String(file?.content || "").startsWith("data:image/"))
      )
      .map((file) => file.content)
      .filter(Boolean);
  const fileBodies = files
    .map((file) => String(file?.content || "").trim())
    .filter((content) => content && !content.startsWith("data:"));
  const fileNames = files.map((file) => String(file?.name || file?.path || "").trim()).filter(Boolean);
  const fileText = fileBodies.join("\n\n") || fileNames.join("\n");
  const textUrlMatch = text.match(/https?:\/\/[^\s<>()]+|www\.[^\s<>()]+/i);
  const url = String(source?.url || textUrlMatch?.[0] || "").trim();
  const kind = images.length > 0 ? "image" : files.length > 0 ? "file" : url ? "link" : "text";
  const now = Date.now();
  const imageOnly = kind === "image" && !text;
  const title = imageOnly ? "图片收藏" : extractFavoriteTitle(text || fileText || "新收藏");
  const summary = imageOnly ? "" : (kind === "link" ? "" : String(source?.summary || text || fileText || "").trim().slice(0, 240));
  const bodySource = text ? "text" : fileBodies.length > 0 ? "text" : files.length > 0 ? "attachment" : url ? "link" : "text";
  const sourceLabel =
    kind === "image"
      ? "图片"
      : kind === "file"
        ? files[0]?.name || "文件"
        : kind === "link"
          ? "链接"
          : source?.source || "文本";
  const tags = Array.isArray(source?.tags)
    ? source.tags.map((tag) => String(tag).trim()).filter(Boolean)
    : [sourceLabel];

  const items = [
    {
      senderName: sourceLabel,
      avatar: source?.avatar || "",
      content: imageOnly ? "" : (text || fileText),
      bodySource,
      timestamp: now,
      isUser: false,
      kind,
      title,
      summary,
      source: sourceLabel,
      url,
      tags,
      files,
      images,
    },
  ];

  return {
    kind,
    title,
    summary,
    source: sourceLabel,
    url,
    tags,
    files,
    items,
  };
}


/**
 * 收藏页：把所有收藏当成一个人的私有仓库来浏览和新增。
 * 以卡片网格展示，每张卡片显示标签、日期、标题和简介。
 */
export function FavoritesView({ isMobile, onBack }) {
  const fileInputRef = useRef(null);
  const imageInputRef = useRef(null);
  const favoritesRequestRef = useRef(0);
  const [favorites, setFavorites] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [activeFavorite, setActiveFavorite] = useState(null);
  const [favoriteQuery, setFavoriteQuery] = useState("");
  const [selectedType, setSelectedType] = useState("all");
  const [showFavoriteSearch, setShowFavoriteSearch] = useState(false);
  const [showCreate, setShowCreate] = useState(false);
  const [draftText, setDraftText] = useState("");
  const [draftFiles, setDraftFiles] = useState([]);
  const [showContactSettings, setShowContactSettings] = useState(false);
  const [favoriteContactEnabled, setFavoriteContactEnabled] = useState(false);
  const [favoriteContactName, setFavoriteContactName] = useState("收藏");
  const [favoriteContactSaving, setFavoriteContactSaving] = useState(false);
  const sessions = useEdenStore((state) => state.sessions);
  const authReady = useAuthStore((state) => state.ready);
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated);

  const loadFavorites = useCallback(async () => {
    const requestId = ++favoritesRequestRef.current;
    setLoading(true);
    setLoadError("");

    try {
      const data = await fetchFavorites();
      if (requestId === favoritesRequestRef.current) {
        setFavorites(data);
        setLoading(false);
      }
      return true;
    } catch (error) {
      if (requestId !== favoritesRequestRef.current) return false;
      console.error("[FavoritesView] failed to load favorites", error);
      setLoadError("收藏加载失败，请点击重试");
      setLoading(false);
      return false;
    }
  }, []);

  const fileToSnapshot = async (file, forceImage = false) => {
    const isImage = forceImage || isLikelyImageFile(file);
    const isText =
      !isImage &&
      (file.type.startsWith("text/") ||
        /\.(md|txt|json|csv|yaml|yml|log|js|jsx|ts|tsx|html|css|xml|ini|env)$/i.test(file.name));
    if (isImage) {
      const content = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(reader.error || new Error("read error"));
        reader.readAsDataURL(file);
      });
      return {
        name: file.name,
        path: file.name,
        content,
        size: file.size,
        type: file.type || "image/*",
        encoding: "base64",
      };
    }
    if (isText) {
      return {
        name: file.name,
        path: file.name,
        content: await file.text(),
        size: file.size,
        type: file.type || "text/plain",
        encoding: "utf8",
      };
    }
    const content = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(reader.error || new Error("read error"));
      reader.readAsDataURL(file);
    });
    return {
      name: file.name,
      path: file.name,
      content,
      size: file.size,
      type: file.type || "application/octet-stream",
      encoding: "base64",
    };
  };

  const addFiles = async (fileList, { imageOnly = false } = {}) => {
    const list = Array.from(fileList || []);
    if (!list.length) return;
    const snapshots = [];
    for (const file of list) {
      const snapshot = await fileToSnapshot(file, imageOnly);
      snapshots.push(snapshot);
    }
    setDraftFiles((prev) => [...prev, ...snapshots]);
  };

  const handlePickFiles = () => fileInputRef.current?.click();
  const handlePickImages = () => imageInputRef.current?.click();

  const removeDraftFile = (index) => {
    setDraftFiles((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handleDraftPaste = async (event) => {
    const clipboardFiles = Array.from(event.clipboardData?.files || []);
    if (clipboardFiles.length > 0) {
      event.preventDefault();
      await addFiles(clipboardFiles, {
        imageOnly: clipboardFiles.some((file) => isLikelyImageFile(file)),
      });
    }
  };

  useEffect(() => {
    if (!authReady || !isAuthenticated) return undefined;
    loadFavorites();
    return () => {
      favoritesRequestRef.current += 1;
    };
  }, [authReady, isAuthenticated, loadFavorites]);



  useEffect(() => {
    let cancelled = false;
    fetch("/api/favorite-contact")
      .then((res) => res.json())
      .then((data) => {
        if (cancelled) return;
        setFavoriteContactEnabled(!!data?.enabled);
        setFavoriteContactName(String(data?.name || "收藏"));
      })
      .catch(() => { });
    return () => {
      cancelled = true;
    };
  }, []);

  const saveFavoriteContact = async () => {
    setFavoriteContactSaving(true);
    try {
      const wasEnabled = favoriteContactEnabled;
      const nextName = favoriteContactName.trim() || "收藏";
      const res = await fetch("/api/favorite-contact", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          enabled: true,
          name: nextName,
        }),
      });
      const data = await res.json();
      if (data?.success) {
        setFavoriteContactEnabled(true);
        setFavoriteContactName(String(data.name || "收藏"));
        setShowContactSettings(false);
        const hasFavoriteSession = sessions.some((session) => session?.metadata?.kind === FAVORITES_CONTACT_KIND);
        if (!wasEnabled || !hasFavoriteSession) {
          wsClient.createSession({
            type: "direct",
            agentIds: [FAVORITES_CONTACT_ID],
            name: String(data.name || nextName),
            metadata: {
              kind: FAVORITES_CONTACT_KIND,
              silent: true,
              activate: false,
            },
          });
        }
      }
    } finally {
      setFavoriteContactSaving(false);
    }
  };

  const handleDelete = async (id, e) => {
    e.stopPropagation();
    try {
      await fetch(`/api/favorites/${id}`, { method: "DELETE" });
      setFavorites((prev) => prev.filter((f) => f.id !== id));
    } catch {
      /* 删除失败保留原状 */
    }
  };

  const fuzzyMatch = (text, query) => {
    const source = String(text || "").toLowerCase();
    const target = String(query || "").trim().toLowerCase();
    if (!target) return true;
    if (source.includes(target)) return true;
    let cursor = 0;
    for (const char of target) {
      cursor = source.indexOf(char, cursor);
      if (cursor === -1) return false;
      cursor += 1;
    }
    return true;
  };

  const typeCounts = useMemo(() => {
    const counts = { all: favorites.length, image: 0, link: 0, text: 0, chat: 0, file: 0 };
    for (const fav of favorites) {
      const c = getFavoriteClassification(fav);
      if (c.isImage) counts.image += 1;
      if (c.isUrl) counts.link += 1;
      if (c.isText) counts.text += 1;
      if (c.isChat) counts.chat += 1;
      if (c.isFile) counts.file += 1;
    }
    return counts;
  }, [favorites]);

  const filteredFavorites = useMemo(() => {
    const query = favoriteQuery.trim();
    return favorites.filter((fav) => {
      if (!matchesFavoriteFilter(fav, selectedType)) {
        return false;
      }
      if (!query) return true;
      const searchableText = [
        fav.title,
        fav.summary,
        fav.source,
        formatFavoriteDateTime(fav.createdAt),
        ...(fav.tags || []),
        ...(fav.items || []).flatMap((item) => [
          item.senderName,
          item.content,
          item.summary,
          item.source,
          item.kind,
          item.isUser ? "我" : "",
        ]),
      ].filter(Boolean).join(" ");
      return fuzzyMatch(searchableText, query);
    });
  }, [favorites, favoriteQuery, selectedType]);

  const currentTab = FAVORITE_FILTER_TABS.find((t) => t.id === selectedType) || FAVORITE_FILTER_TABS[0];

  const favoriteFilterTabs = (
    <div className="flex items-center gap-1.5 overflow-x-auto py-0.5 no-scrollbar">
      {FAVORITE_FILTER_TABS.map((tab) => {
        const Icon = tab.icon;
        const count = typeCounts[tab.id] ?? 0;
        const isActive = selectedType === tab.id;
        return (
          <button
            key={tab.id}
            type="button"
            onClick={() => setSelectedType(tab.id)}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-xl px-2.5 py-1.5 text-xs font-medium transition-all duration-150 cursor-pointer select-none shrink-0 border",
              isActive
                ? "bg-primary text-primary-foreground border-transparent shadow-xs font-semibold scale-[1.02]"
                : "bg-card/70 text-muted-foreground hover:bg-muted/60 hover:text-foreground border-border/40 hover:border-border/70 shadow-2xs"
            )}
          >
            <Icon className={cn("h-3.5 w-3.5 shrink-0 transition-transform", isActive ? "scale-105" : "opacity-75")} />
            <span>{tab.label}</span>
            <span
              className={cn(
                "tabular-nums text-[10px] px-1.5 py-0.2 rounded-full font-mono transition-colors min-w-[16px] text-center leading-none",
                isActive
                  ? "bg-primary-foreground/20 text-primary-foreground font-semibold"
                  : "bg-muted text-muted-foreground/80"
              )}
            >
              {count}
            </span>
          </button>
        );
      })}
    </div>
  );

  const handleCreate = async () => {
    const draft = buildFavoriteDraft({
      text: draftText,
      files: draftFiles,
    });
    if (!String(draftText).trim() && draftFiles.length === 0) return;
    const payload = {
      title: draft.title,
      kind: draft.kind,
      summary: draft.summary,
      source: draft.source,
      url: draft.url,
      tags: draft.tags,
      files: draftFiles,
      items: draft.items,
    };
    const res = await fetch("/api/favorites", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data?.success) {
      setShowCreate(false);
      setDraftText("");
      setDraftFiles([]);
      await loadFavorites();
      if (draft.kind === "link") {
        setTimeout(() => loadFavorites(), 8000);
      }
    }
  };

  const favoriteSearchInput = (
    <SearchField
      value={favoriteQuery}
      onChange={(e) => setFavoriteQuery(e.target.value)}
      placeholder="搜索收藏"
      onClear={() => setFavoriteQuery("")}
      className="h-9 w-full rounded-xl bg-card/70 border-border/50 focus-within:bg-card focus-within:border-primary/60 shadow-2xs transition-all"
      inputClassName="text-sm"
    />
  );

  const favoriteList = (
    <>
      {loading ? (
        <div className="flex items-center justify-center py-20 text-muted-foreground text-sm">
          加载中...
        </div>
      ) : loadError ? (
        <div className="flex flex-col items-center justify-center gap-3 py-24 text-muted-foreground">
          <RefreshCw className="h-10 w-10 opacity-30" />
          <p className="text-sm">{loadError}</p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={loadFavorites}
          >
            重试
          </Button>
        </div>
      ) : favorites.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-24 gap-3 text-muted-foreground">
          <Star className="w-10 h-10 opacity-30" />
          <p className="text-sm">还没有收藏</p>
          <p className="text-xs opacity-70">点击右上角 +，把文件、文本、链接或图片放进你的收藏仓库</p>
        </div>
      ) : filteredFavorites.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-24 gap-3 text-muted-foreground">
          <Search className="w-10 h-10 opacity-30" />
          <p className="text-sm">
            {favoriteQuery && selectedType !== "all"
              ? `在「${currentTab.label}」中没有匹配的收藏`
              : selectedType !== "all"
                ? `还没有「${currentTab.label}」类型的收藏`
                : "没有匹配的收藏"}
          </p>
          <div className="flex items-center gap-2.5">
            {favoriteQuery && (
              <button
                type="button"
                onClick={() => setFavoriteQuery("")}
                className="text-xs text-primary/80 hover:text-primary transition-colors cursor-pointer"
              >
                清空搜索
              </button>
            )}
            {selectedType !== "all" && (
              <button
                type="button"
                onClick={() => setSelectedType("all")}
                className="text-xs text-primary/80 hover:text-primary transition-colors cursor-pointer"
              >
                查看全部收藏
              </button>
            )}
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {filteredFavorites.map((fav) => {
            const items = fav.items || [];
            const previewImages = collectFavoriteImages(fav);
            const kind = fav.kind || items[0]?.kind || "chat";
            const itemContent = String(items[0]?.content || "").trim();
            const imageFileNames = [
              ...(Array.isArray(fav.files) ? fav.files : []),
              ...(Array.isArray(items[0]?.files) ? items[0].files : []),
            ]
              .map((file) => String(file?.name || file?.path || "").trim())
              .filter(Boolean);
            const imageOnly = kind === "image" || (
              previewImages.length > 0 &&
              items.length === 1 &&
              (!itemContent || imageFileNames.includes(itemContent))
            ) || (
                items.length === 1 &&
                isImageFilename(itemContent) &&
                (items[0]?.senderName === "图片" || isImageFilename(fav.title))
              );
            const tags = imageOnly
              ? ["图片"]
              : (fav.tags && fav.tags.length > 0 ? fav.tags : items[0]?.tags || []).slice(0, 3);
            const summary = imageOnly ? "" : (fav.summary || items[0]?.summary || items[0]?.content || "");
            const source = imageOnly ? "图片" : (fav.source || items[0]?.source || (kind === "chat" ? "聊天" : kind));
            const title = imageOnly ? "" : normalizeFavoriteTitle(fav.title);
            return (
              <div
                key={fav.id}
                onClick={() => setActiveFavorite(fav)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    setActiveFavorite(fav);
                  }
                }}
                role="button"
                tabIndex={0}
                className="group flex min-h-[168px] cursor-pointer flex-col rounded-lg border border-border/70 bg-card p-3.5 outline-none transition-[border-color,background-color] hover:border-foreground/25 hover:bg-muted/10 focus-visible:ring-2 focus-visible:ring-primary/30"
              >
                {!imageOnly && (
                  <div className="min-w-0">
                    <div className="text-sm font-medium text-foreground line-clamp-2 leading-5">
                      {title}
                    </div>
                    <div className="mt-1.5 text-xs leading-5 text-muted-foreground line-clamp-3">
                      {summary || (kind === "link" ? "AI 总结中..." : "暂无简介")}
                    </div>
                  </div>
                )}
                {previewImages.length > 0 && (
                  <div className={`${imageOnly ? "" : "mt-3"} grid grid-cols-3 gap-1.5`}>
                    {previewImages.map((src, idx) => (
                      <img
                        key={`${src.slice(0, 24)}-${idx}`}
                        src={src}
                        alt=""
                        loading="lazy"
                        className="aspect-square w-full rounded-md object-cover"
                      />
                    ))}
                  </div>
                )}

                <div className="mt-auto pt-4">
                  <div className="flex items-end justify-between gap-3">
                    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5 text-[11px] leading-none text-muted-foreground">
                      {(tags.length > 0 ? tags : [source]).map((tag, idx) => (
                        <span key={tag} className="inline-flex items-center gap-1">
                          {idx > 0 && <span className="text-muted-foreground/40">•</span>}
                          <span className={`rounded-md px-2 py-0.5 text-[11px] ${favoriteTagTone(tag)}`}>
                            {tag}
                          </span>
                        </span>
                      ))}
                      <span className="text-muted-foreground/50">•</span>
                      <span>{formatFavoriteDate(fav.createdAt)}</span>
                    </div>
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={(e) => handleDelete(fav.id, e)}
                      className="h-7 w-7 shrink-0 rounded-md text-muted-foreground opacity-0 group-hover:opacity-100 focus-visible:opacity-100 hover:bg-destructive/10 hover:text-destructive transition-all"
                      title="删除收藏"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </Button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </>
  );

  const createPanel = (
    <Dialog open={showCreate} onOpenChange={setShowCreate}>
      <DialogContent hideClose className="w-[92vw] max-w-2xl p-0 gap-0 border-0 bg-background overflow-hidden shadow-none">
        <div className="flex min-h-[420px] flex-col p-4 sm:p-5">
          <div className="flex-1 overflow-hidden rounded-[24px] bg-transparent">
            <textarea
              value={draftText}
              onChange={(e) => setDraftText(e.target.value)}
              onPaste={handleDraftPaste}
              placeholder="粘贴内容"
              className="h-full min-h-[320px] w-full resize-none border-0 bg-transparent px-4 py-4 text-sm leading-6 outline-none placeholder:text-muted-foreground/70"
            />
          </div>

          <div className="mt-2 flex items-end justify-between gap-3">
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <Button type="button" variant="ghost" size="icon" onClick={handlePickFiles} className="h-8 w-8 rounded-lg text-muted-foreground">
                  <Paperclip className="h-4 w-4" />
                </Button>
                <Button type="button" variant="ghost" size="icon" onClick={handlePickImages} className="h-8 w-8 rounded-lg text-muted-foreground">
                  <Image className="h-4 w-4" />
                </Button>
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  className="hidden"
                  onChange={(e) => addFiles(e.target.files)}
                />
                <input
                  ref={imageInputRef}
                  type="file"
                  accept="image/*"
                  multiple
                  className="hidden"
                  onChange={(e) => addFiles(e.target.files, { imageOnly: true })}
                />
                {draftFiles.map((file, idx) => (
                  <button
                    key={`${file.name || file.path || "file"}-${idx}`}
                    type="button"
                    onClick={() => removeDraftFile(idx)}
                    className="inline-flex max-w-full items-center gap-1.5 rounded-full bg-muted/35 px-3 py-1.5 text-xs text-muted-foreground transition-colors hover:bg-destructive/10 hover:text-destructive"
                  >
                    <span className="truncate">{file.name || file.path || "文件"}</span>
                    <span className="text-[10px]">×</span>
                  </button>
                ))}
              </div>
            </div>

            <Button
              onClick={handleCreate}
              size="icon"
              className="h-10 w-10 shrink-0 rounded-full"
              disabled={!draftText.trim() && draftFiles.length === 0}
              aria-label="发送"
            >
              <Send className="h-4 w-4" />
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );

  const contactSettingsPanel = (
    <Dialog open={showContactSettings} onOpenChange={setShowContactSettings}>
      <DialogContent className="w-[92vw] max-w-sm rounded-xl p-5">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-base">
            <ContactRound className="h-4 w-4 text-primary" />
            收藏联系人
          </DialogTitle>
        </DialogHeader>
        <div className="space-y-5 pt-2">
          <div>
            <div className="text-sm font-medium text-foreground">在聊天中启用</div>
            <div className="mt-1 text-xs leading-5 text-muted-foreground">发给这个联系人和转发到这里都会自动收藏。</div>
          </div>

          <label className="block">
            <span className="mb-2 block text-sm font-medium text-foreground">联系人名称</span>
            <div className="flex items-center gap-2 rounded-lg border border-border bg-muted/20 px-3 focus-within:border-primary/60">
              <Pencil className="h-3.5 w-3.5 text-muted-foreground" />
              <input
                value={favoriteContactName}
                onChange={(event) => setFavoriteContactName(event.target.value.slice(0, 40))}
                maxLength={40}
                placeholder="收藏"
                className="h-10 min-w-0 flex-1 bg-transparent text-sm outline-none"
              />
            </div>
          </label>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setShowContactSettings(false)}>取消</Button>
            <Button onClick={saveFavoriteContact} disabled={favoriteContactSaving}>
              {favoriteContactSaving ? "处理中..." : favoriteContactEnabled ? "保存" : "启用"}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );

  const detailPanel = (
    <FavoriteDetailPanel
      favorite={activeFavorite}
      isMobile={isMobile}
      onClose={() => setActiveFavorite(null)}
      onUpdate={(updatedFavorite) => {
        setFavorites((current) =>
          current.map((favorite) =>
            favorite.id === updatedFavorite.id ? updatedFavorite : favorite
          )
        );
        setActiveFavorite(updatedFavorite);
      }}
    />
  );

  if (isMobile) {
    return (
      <MobileSubpageShell
        title="收藏"
        onBack={onBack}
        right={
          <div className="flex items-center gap-1.5">
            <MobileSearchButton
              active={showFavoriteSearch}
              onClick={() => {
                setShowFavoriteSearch((visible) => {
                  if (visible) setFavoriteQuery("");
                  return !visible;
                });
              }}
              label={showFavoriteSearch ? "关闭搜索" : "搜索收藏"}
            />
            <Button
              size="icon"
              variant="outline"
              className="h-9 w-9 shrink-0 rounded-xl border-border/60 bg-card hover:bg-muted/50 text-muted-foreground hover:text-foreground shadow-2xs"
              onClick={() => setShowContactSettings(true)}
              title="收藏联系人"
              aria-label="收藏联系人"
            >
              <BookmarkPlus className="h-4 w-4" />
            </Button>
            <Button
              size="icon"
              className="h-9 w-9 shrink-0 rounded-xl shadow-sm"
              onClick={() => setShowCreate(true)}
              title="新建收藏"
              aria-label="新建收藏"
            >
              <Plus className="h-4 w-4" />
            </Button>
          </div>
        }
        contentClassName="px-4 py-4"
      >
        {showFavoriteSearch && <div className="mb-3">{favoriteSearchInput}</div>}
        <div className="mb-3 flex items-center gap-1.5 overflow-x-auto pb-1 no-scrollbar">{favoriteFilterTabs}</div>
        {favoriteList}
        {createPanel}
        {contactSettingsPanel}
        {detailPanel}
      </MobileSubpageShell>
    );
  }

  return (
    <div className="flex h-full flex-col relative overflow-hidden">
      <div className="flex flex-col gap-3.5 border-b border-border/40 px-4 pt-4 pb-3.5 md:px-6 md:pt-4 md:pb-3.5 flex-shrink-0 bg-background/50">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-2.5 min-w-0">
            {isMobile && <MobileBackButton onClick={onBack} label="返回发现" className="mr-1.5" />}
            <div className="min-w-0">
              <div className="flex items-center gap-2.5">
                <h1 className="text-xl font-bold tracking-tight text-foreground">收藏</h1>
                <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium font-mono tabular-nums bg-muted/50 text-muted-foreground border border-border/40">
                  {favorites.length} 项
                </span>
              </div>
              <p className="mt-0.5 text-xs text-muted-foreground leading-normal">
                文件、文本、链接与图片
              </p>
            </div>
          </div>
          <div className="flex w-full max-w-[380px] items-center gap-2">
            <div className="flex-1 min-w-0">{favoriteSearchInput}</div>
            <Button
              size="icon"
              variant="outline"
              className="h-9 w-9 shrink-0 rounded-xl border-border/60 bg-card hover:bg-muted/50 text-muted-foreground hover:text-foreground shadow-2xs transition-all"
              onClick={() => setShowContactSettings(true)}
              title="收藏联系人设置"
              aria-label="收藏联系人设置"
            >
              <BookmarkPlus className="h-4 w-4" />
            </Button>
            <Button
              size="icon"
              className="h-9 w-9 shrink-0 rounded-xl shadow-sm transition-all hover:scale-105 active:scale-95"
              onClick={() => setShowCreate(true)}
              title="新建收藏"
              aria-label="新建收藏"
            >
              <Plus className="h-4 w-4" />
            </Button>
          </div>
        </div>

        <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar pt-0.5">
          {favoriteFilterTabs}
        </div>
      </div>

      <div className="chat-message-scrollbar flex-1 overflow-y-auto px-4 py-4 md:px-6 md:py-4">
        {favoriteList}
      </div>

      {createPanel}
      {contactSettingsPanel}
      {detailPanel}
    </div>
  );
}

export function FavoriteImageThumbnail({ src, label, onPreview, className }) {
  return (
    <button
      type="button"
      onClick={() => onPreview(src)}
      aria-label={`放大查看${label}`}
      className={cn(
        "group overflow-hidden border border-border/40 bg-muted/20 text-left transition-colors hover:border-primary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        className
      )}
    >
      <img
        src={src}
        alt={label}
        loading="lazy"
        className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.03]"
      />
    </button>
  );
}

export function FavoriteDetailPanel({ favorite, isMobile, onClose, onUpdate }) {
  const [isEditing, setIsEditing] = useState(false);
  const [titleDraft, setTitleDraft] = useState(favorite?.title || "");
  const [itemsDraft, setItemsDraft] = useState(() =>
    Array.isArray(favorite?.items) ? favorite.items.map((item) => ({ ...item })) : []
  );
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [previewImage, setPreviewImage] = useState(null);

  useEffect(() => {
    if (!previewImage) return undefined;
    const closePreviewOnEscape = (event) => {
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      setPreviewImage(null);
    };
    window.addEventListener("keydown", closePreviewOnEscape, true);
    return () => window.removeEventListener("keydown", closePreviewOnEscape, true);
  }, [previewImage]);

  useEffect(() => {
    setPreviewImage(null);
  }, [favorite?.id]);

  if (!favorite) return null;

  const displayedFavorite = isEditing
    ? { ...favorite, title: titleDraft, items: itemsDraft }
    : favorite;
  const items = Array.isArray(displayedFavorite.items) ? displayedFavorite.items : [];
  const files = Array.isArray(displayedFavorite.files) ? displayedFavorite.files : [];
  const primaryItem = items[0] || {
    senderName: displayedFavorite.source || displayedFavorite.kind || "收藏",
    avatar: "",
    content: displayedFavorite.summary || displayedFavorite.title || displayedFavorite.source || displayedFavorite.url || "",
    images: [],
    timestamp: displayedFavorite.createdAt || Date.now(),
    isUser: false,
    kind: displayedFavorite.kind || "chat",
    title: displayedFavorite.title || "",
    summary: displayedFavorite.summary || "",
    source: displayedFavorite.source || "",
    url: displayedFavorite.url || "",
    tags: [],
  };
  const primaryContent = primaryItem?.content || "";
  const extraItems = items.length > 0 ? items.slice(1) : [];
  const primaryFiles = Array.isArray(primaryItem?.files) ? primaryItem.files : [];
  const itemImages = Array.from(new Set([
    ...(Array.isArray(displayedFavorite?.images) ? displayedFavorite.images : []),
    ...collectFavoriteItemImages(primaryItem),
    ...(files.filter(isImageSnapshot).map((file) => file.content)),
  ].filter(isRenderableImageSrc))).slice(0, 6);
  const imageFileNames = [
    ...files,
    ...primaryFiles,
  ].map((file) => String(file?.name || file?.path || "").trim()).filter(Boolean);
  const rawPrimaryText = String(primaryContent || favorite.summary || "").trim();
  const imageOnly = displayedFavorite.kind === "image" || (
    itemImages.length > 0 &&
    items.length <= 1 &&
    (!rawPrimaryText || imageFileNames.includes(rawPrimaryText))
  ) || (
      items.length <= 1 &&
      isImageFilename(rawPrimaryText) &&
      (primaryItem?.senderName === "图片" || isImageFilename(displayedFavorite.title))
    );
  const tags = imageOnly
    ? ["图片"]
    : (displayedFavorite.tags && displayedFavorite.tags.length > 0 ? displayedFavorite.tags : primaryItem?.tags || []).filter(Boolean);
  const title = imageOnly ? "" : normalizeFavoriteTitle(displayedFavorite.title);
  const bodyText = stripLeadingDuplicateHeading(
    imageOnly ? "" : (primaryContent || displayedFavorite.summary || displayedFavorite.source || displayedFavorite.url || ""),
    displayedFavorite.title
  );
  const editorFillsPanel = isEditing &&
    !imageOnly &&
    extraItems.length === 0 &&
    itemImages.length === 0 &&
    files.length === 0 &&
    primaryFiles.length === 0;

  const startEditing = () => {
    setTitleDraft(favorite.title || "");
    setItemsDraft(items.map((item) => ({ ...item })));
    setSaveError("");
    setIsEditing(true);
  };

  const cancelEditing = () => {
    setTitleDraft(favorite.title || "");
    setItemsDraft((Array.isArray(favorite.items) ? favorite.items : []).map((item) => ({ ...item })));
    setSaveError("");
    setIsEditing(false);
  };

  const updateItemContent = (index, content) => {
    setItemsDraft((current) => {
      if (current.length === 0) {
        return [{ ...primaryItem, content }];
      }
      return current.map((item, itemIndex) =>
        itemIndex === index ? { ...item, content } : item
      );
    });
  };

  const saveEditing = async () => {
    const title = titleDraft.trim();
    if (!title) {
      setSaveError("标题不能为空");
      return;
    }

    setIsSaving(true);
    setSaveError("");
    try {
      const response = await fetch(`/api/favorites/${encodeURIComponent(favorite.id)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, items: itemsDraft }),
      });
      if (!response.ok) throw new Error(`Failed to update favorite: ${response.status}`);
      onUpdate({ ...favorite, title, items: itemsDraft });
      setIsEditing(false);
    } catch (error) {
      console.error("[FavoriteDetailPanel] failed to update favorite", error);
      setSaveError("保存失败，请稍后重试");
    } finally {
      setIsSaving(false);
    }
  };

  const imagePreview = previewImage ? (
    <ModalPortal>
      <div
        className="fixed inset-0 z-[220] flex items-center justify-center bg-black/80 p-6 backdrop-blur-sm animate-in fade-in duration-150"
        role="dialog"
        aria-modal="true"
        aria-label="图片预览"
        onClick={() => setPreviewImage(null)}
      >
        <Button
          variant="ghost"
          size="icon"
          onClick={() => setPreviewImage(null)}
          className="absolute right-5 top-5 z-10 size-9 rounded-full bg-black/45 text-white/80 hover:bg-black/70 hover:text-white"
          aria-label="关闭图片预览"
          title="关闭"
        >
          <X className="size-5" />
        </Button>
        <img
          src={previewImage}
          alt="收藏图片预览"
          onClick={(event) => event.stopPropagation()}
          className="max-h-[calc(100vh-3rem)] max-w-[calc(100vw-3rem)] rounded-lg object-contain shadow-2xl"
        />
      </div>
    </ModalPortal>
  ) : null;

  const content = (
    <div className="flex h-full min-h-0 flex-1 flex-col">
      <div className="shrink-0 border-b border-border/50 px-5 py-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            {isEditing ? (
              <input
                value={titleDraft}
                onChange={(event) => setTitleDraft(event.target.value)}
                aria-label="收藏标题"
                className="w-full min-w-0 border-b border-border/70 bg-transparent py-0.5 text-base font-semibold leading-6 text-foreground outline-none focus:border-primary"
              />
            ) : (
              title && <h3 className="text-base font-semibold leading-6 text-foreground">{title}</h3>
            )}
            <div className={`${title ? "mt-1" : ""} flex flex-wrap items-center gap-1.5 text-[12px] text-muted-foreground`}>
              <span>{formatFavoriteDateTime(displayedFavorite.createdAt)}</span>
              {tags.length > 0 && (
                <>
                  <span className="text-muted-foreground/40">•</span>
                  {tags.map((tag) => (
                    <span
                      key={tag}
                      className={`inline-flex items-center rounded-md px-2 py-0.5 text-[11px] font-medium ${favoriteTagTone(tag)}`}
                    >
                      {tag}
                    </span>
                  ))}
                </>
              )}
              {!imageOnly && displayedFavorite.source && (
                <>
                  <span className="text-muted-foreground/40">•</span>
                  <span>{displayedFavorite.source}</span>
                </>
              )}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            {isEditing ? (
              <>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={saveEditing}
                  disabled={isSaving}
                  className="size-8 rounded-md text-muted-foreground hover:text-primary"
                  aria-label="保存收藏"
                  title="保存"
                >
                  <Check className="size-4" />
                </Button>
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={cancelEditing}
                  disabled={isSaving}
                  className="size-8 rounded-md text-muted-foreground"
                  aria-label="取消编辑"
                  title="取消编辑"
                >
                  <X className="size-4" />
                </Button>
              </>
            ) : (
              <Button
                variant="ghost"
                size="icon"
                onClick={startEditing}
                className="size-8 rounded-md text-muted-foreground hover:text-primary"
                aria-label="编辑收藏"
                title="编辑"
              >
                <Pencil className="size-4" />
              </Button>
            )}
            {!isEditing && (
              <Button variant="ghost" size="icon" onClick={onClose} className="-mr-1 size-8 rounded-md text-muted-foreground" aria-label="关闭收藏详情">
                <X className="size-4" />
              </Button>
            )}
          </div>
        </div>
      </div>

      <div
        className={cn(
          "chat-message-scrollbar min-h-0 flex-1 overflow-y-auto px-5 py-4",
          editorFillsPanel && "flex flex-col overflow-hidden"
        )}
      >
        {!imageOnly && (files.length > 0 || primaryFiles.length > 0) && (
          <div className="mt-4 space-y-2">
            <div className="text-xs font-medium text-muted-foreground">文件</div>
            <div className="space-y-2">
              {(files.length > 0 ? files : primaryFiles).map((file, idx) => (
                <div key={`${file.name || "file"}-${idx}`} className="rounded-lg border border-border/60 bg-card p-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="truncate font-medium text-foreground">{file.name || file.path || "文件"}</div>
                      <div className="text-[11px] text-muted-foreground">
                        {file.type || "unknown"} · {Math.max(1, Math.round((file.size || 0) / 1024))} KB
                      </div>
                    </div>
                    {file.encoding === "base64" && String(file.type || "").startsWith("image/") ? (
                      <FavoriteImageThumbnail
                        src={file.content}
                        label={file.name || "收藏图片"}
                        onPreview={setPreviewImage}
                        className="h-12 w-12 rounded-lg"
                      />
                    ) : null}
                  </div>
                  {file.encoding === "utf8" && String(file.content || "").trim() && (
                    <div className="mt-3 whitespace-pre-wrap break-words rounded-lg bg-muted/20 px-3 py-2 text-[13px] leading-6 text-foreground/90">
                      <MarkdownView content={file.content} variant="agent" />
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}

        {(bodyText || itemImages.length > 0 || extraItems.length > 0) && (
          <div className={cn("mt-4 space-y-3", editorFillsPanel && "mt-0 flex min-h-0 flex-1 flex-col")}>
            {itemImages.length > 0 && (
              <div className="grid grid-cols-3 gap-2">
                {itemImages.slice(0, 6).map((src, imageIdx) => (
                  <FavoriteImageThumbnail
                    key={`${imageIdx}-${src.slice(0, 12)}`}
                    src={src}
                    label={`收藏图片 ${imageIdx + 1}`}
                    onPreview={setPreviewImage}
                    className="aspect-square w-full rounded-md"
                  />
                ))}
              </div>
            )}
            {(bodyText || isEditing) && (
              <div className={cn("space-y-3", editorFillsPanel && "flex min-h-0 flex-1 flex-col")}>
                {isEditing ? (
                  <textarea
                    value={primaryItem.content || ""}
                    onChange={(event) => updateItemContent(0, event.target.value)}
                    aria-label="收藏内容"
                    rows={6}
                    className={cn(
                      "w-full rounded-md border border-border/70 bg-muted/20 px-3 py-2 text-[14px] leading-7 text-foreground outline-none focus:border-primary",
                      editorFillsPanel ? "min-h-0 flex-1 resize-none" : "resize-y"
                    )}
                  />
                ) : (
                  <div className="break-words text-[14px] leading-7 text-foreground/90">
                    <MarkdownView
                      content={bodyText}
                      variant="article"
                      className="text-[15px] prose-headings:mt-6 prose-headings:mb-3 prose-p:my-3 prose-ul:my-3 prose-ol:my-3 prose-li:my-1"
                    />
                  </div>
                )}
              </div>
            )}

            {extraItems.map((item, idx) => {
              const images = collectFavoriteItemImages(item);
              return (
                <div key={`${item.senderName || "item"}-${idx + 1}`} className="space-y-3">
                  {(item.bodySource ? item.bodySource === "text" : true) && (item.content || isEditing) && (
                    isEditing ? (
                      <textarea
                        value={item.content || ""}
                        onChange={(event) => updateItemContent(idx + 1, event.target.value)}
                        aria-label={`收藏内容 ${idx + 2}`}
                        rows={4}
                        className="w-full resize-y rounded-md border border-border/70 bg-muted/20 px-3 py-2 text-[14px] leading-7 text-foreground outline-none focus:border-primary"
                      />
                    ) : (
                      <div className="break-words text-[14px] leading-7 text-foreground/90">
                        <MarkdownView content={item.content} variant="agent" />
                      </div>
                    )
                  )}
                  {images.length > 0 && (
                    <div className="grid grid-cols-3 gap-2">
                      {images.slice(0, 6).map((src, imageIdx) => (
                        <FavoriteImageThumbnail
                          key={`${idx}-${imageIdx}`}
                          src={src}
                          label={`收藏图片 ${imageIdx + 1}`}
                          onPreview={setPreviewImage}
                          className="aspect-square w-full rounded-md"
                        />
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
        {saveError && <div className="mt-4 text-sm text-destructive">{saveError}</div>}
      </div>
    </div>
  );

  if (isMobile) {
    return (
      <>
        <AnimatePresence>
          <div className="fixed inset-0 z-[120]">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="absolute inset-0 bg-black/35"
              onClick={onClose}
            />
            <motion.div
              initial={{ y: "100%" }}
              animate={{ y: 0 }}
              exit={{ y: "100%" }}
              transition={{ type: "spring", stiffness: 320, damping: 34 }}
              className="absolute inset-x-0 bottom-0 h-[82vh] overflow-hidden rounded-t-xl border-t border-border/60 bg-background shadow-lg"
            >
              {content}
            </motion.div>
          </div>
        </AnimatePresence>
        {imagePreview}
      </>
    );
  }

  return (
    <>
      <Dialog open={!!favorite} onOpenChange={(open) => !open && onClose()}>
        <DialogContent
          className="w-[88vw] h-[80vh] max-w-2xl overflow-hidden rounded-xl p-0 gap-0 border-border/70 bg-background shadow-lg [&>button]:hidden"
        >
          <DialogHeader className="sr-only">
            <DialogTitle>{title || "收藏详情"}</DialogTitle>
            <DialogDescription>查看或编辑已收藏的内容。</DialogDescription>
          </DialogHeader>
          {content}
        </DialogContent>
      </Dialog>
      {imagePreview}
    </>
  );
}
