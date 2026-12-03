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
  Quote,
  ContactRound,
  BookmarkPlus,
  Check,
  Pencil,
  Layers,
  Link2,
  FileText,
  MessageSquare,
  Film,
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
import { ModelsContent } from "./ModelsPage";
import { SkillsContent } from "./SkillsConfigPage";
import { McpsContent } from "./McpsPage";
import { useThemeStore } from "@/store/themeStore";
import { useEdenStore } from "@/store/useEdenStore";
import { useAuthStore } from "@/store/authStore";
import { fetchFavorites } from "@/services/api/favorites";
import { wsClient } from "@/utils/WebSocketClient";
import { cn } from "@/lib/utils";
import { readFileAsAttachment, VIDEO_NAME_RE } from "~/utils/chatAttachments";
import {
  IMAGE_NAME_RE,
  isClipboardImageItem,
  nameClipboardImage,
} from "@/components/layout/chat/ChatWindowParts";
import { FAVORITES_CONTACT_ID, FAVORITES_CONTACT_KIND } from "@/constants/favoritesContact";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  getStoredMomentsBackground,
  pickRandomMomentsBackground,
  storeMomentsBackground,
} from "@/utils/momentsBackgrounds";

import {
  useMediaQuery,
  IconTile,
  ZongziIcon,
  ColorZongziIcon,
  OrangeSliceIcon,
  CapabilityPanel,
  MobileSubpageHeader,
  MobileSubpageShell,
  DISCOVERY_ICON_COLORS,
  getWeChatColors,
  FavoriteItemAvatar,
  formatFavoriteDate,
  formatFavoriteDateTime,
  extractFavoriteTitle,
  normalizeFavoriteTitle,
  stripLeadingDuplicateHeading,
  isLikelyImageFile,
  isImageFilename,
  favoriteTagTone,
  FAVORITE_FILTER_TABS,
  getFavoriteClassification,
  matchesFavoriteFilter,
  buildFavoriteDraft,
  FavoritesView,
  FavoriteImageThumbnail,
  FavoriteDetailPanel,
} from "./timeline/TimelineFavoritesView";
export { getWeChatColors };

import {
  SEARCH_SELECTED_AGENTS_KEY,
  SEARCH_SUMMARIZER_KEY,
  EMPTY_SEARCH_MESSAGES,
  SearchAgentAvatar,
  AgentFacepile,
  AgentPickerPopover,
  SearchResultCard,
  SearchView,
} from "./timeline/TimelineSearchView";
import {
  MomentsCover,
  TimelineCard,
  MomentAttachmentCard,
  AttachmentPreviewDialog,
  SimpleAction,
  ActionButton,
} from "./timeline/TimelineMomentsComponents";

export function TimelinePage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const initialSubView = searchParams.get("subView") || searchParams.get("tab") || "discovery";
  const [subView, setSubView] = useState(initialSubView);

  useEffect(() => {
    const tab = searchParams.get("subView") || searchParams.get("tab");
    if (tab && tab !== subView) {
      setSubView(tab);
    }
  }, [searchParams]);

  const [officialArticleOpen, setOfficialArticleOpen] = useState(false);
  const [modelsHeaderActions, setModelsHeaderActions] = useState(null);
  const [skillsHeaderActions, setSkillsHeaderActions] = useState(null);
  const [mcpsHeaderActions, setMcpsHeaderActions] = useState(null);
  const [miniProgramsHeaderActions, setMiniProgramsHeaderActions] = useState(null);
  const [momentsCover, setMomentsCover] = useState(() => getStoredMomentsBackground());

  const { theme } = useThemeStore();
  const colors = useMemo(() => getWeChatColors(theme), [theme]);
  const [activeRowId, setActiveRowId] = useState(null);
  const [showToast, setShowToast] = useState(null);
  const [attachmentPreview, setAttachmentPreview] = useState(null);
  const [isMomentComposerOpen, setIsMomentComposerOpen] = useState(false);
  const [momentDraft, setMomentDraft] = useState("");
  const [momentMedia, setMomentMedia] = useState([]);
  const [momentSubmitting, setMomentSubmitting] = useState(false);
  const momentFileInputRef = useRef(null);

  // Auto-dismiss toast
  useEffect(() => {
    if (showToast) {
      const timer = setTimeout(() => setShowToast(null), 2000);
      return () => clearTimeout(timer);
    }
  }, [showToast]);

  useEffect(() => {
    const onUploadError = (event) => {
      const detail = event?.detail;
      if (!detail || detail.sessionId) return;
      setShowToast(detail.error || "媒体上传失败，请稍后重试");
    };
    window.addEventListener("ahub:upload-error", onUploadError);
    return () => window.removeEventListener("ahub:upload-error", onUploadError);
  }, []);

  // 移动端/桌面端 响应式检测
  const isMobile = useMediaQuery("(max-width: 767px)");

  // 移动端进入发现页二级子页面（朋友圈/公众号/收藏/模型/技能/MCP/搜一搜/小程序）时，
  // 通知 App 隐藏底部导航，让子页面以「全屏新页面」呈现。
  const setDiscoverSubpageOpen = useEdenStore((state) => state.setDiscoverSubpageOpen);
  useEffect(() => {
    setDiscoverSubpageOpen(isMobile && subView !== "discovery");
    return () => setDiscoverSubpageOpen(false);
  }, [isMobile, subView, setDiscoverSubpageOpen]);

  useEffect(() => {
    if (subView !== "articles") setOfficialArticleOpen(false);
  }, [subView]);
  const storeMoments = useEdenStore((state) => state.moments) || [];
  const storeArticles = useEdenStore((state) => state.articles) || [];
  const sessions = useEdenStore((state) => state.sessions) || [];
  const activeSessionId = useEdenStore((state) => state.activeSessionId);
  const momentsSeenTs = useEdenStore((state) => state.momentsSeenTs);
  const articlesSeenTs = useEdenStore((state) => state.articlesSeenTs);
  const markMomentsSeen = useEdenStore((state) => state.markMomentsSeen);
  const markArticlesSeen = useEdenStore((state) => state.markArticlesSeen);
  const searchSeenTs = useEdenStore((state) => state.searchSeenTs);
  const searchLastCompletedTs = useEdenStore((state) => state.searchLastCompletedTs);
  const markSearchSeen = useEdenStore((state) => state.markSearchSeen);

  // Unread = a feed item newer than the last time the user viewed that feed.
  const hasUnreadMoments = useMemo(
    () => storeMoments.some((m) => (m.timestamp || 0) > momentsSeenTs),
    [storeMoments, momentsSeenTs]
  );

  // 搜一搜完成红点：搜索在后台跑（切走页面也不中断），用完成时间水位判断有没有
  // 用户还没看过的结果；正停在搜一搜页面时不显示，避免刚出结果就自己闪一下红点。
  const hasUnreadSearch = subView !== "search" && searchLastCompletedTs > searchSeenTs;

  // 朋友圈入口右侧的头像 = 最新一条朋友圈发布者的真实头像（仿微信）。
  // 没有任何朋友圈时返回 null，不显示假的机器人头像。
  const latestMoment = useMemo(
    () =>
      storeMoments.reduce(
        (latest, m) =>
          !latest || (m.timestamp || 0) > (latest.timestamp || 0) ? m : latest,
        null
      ),
    [storeMoments]
  );
  const latestMomentAvatar = latestMoment
    ? latestMoment.agentAvatar || latestMoment.metadata?.avatar || null
    : null;
  const latestMomentName = latestMoment
    ? latestMoment.agentName || latestMoment.metadata?.agentName || latestMoment.agentId || ""
    : "";
  const hasUnreadArticles = useMemo(
    () => storeArticles.some((a) => (a.publishedAt || a.timestamp || 0) > articlesSeenTs),
    [storeArticles, articlesSeenTs]
  );

  const formatTimestamp = (ts) => {
    const diff = Date.now() - ts;
    const mins = Math.floor(diff / 60000);
    const hours = Math.floor(mins / 60);
    const days = Math.floor(hours / 24);

    if (mins < 1) return "刚刚";
    if (mins < 60) return `${mins} 分钟前`;
    if (hours < 24) return `${hours} 小时前`;
    return `${days} 天前`;
  };

  const timeline = useMemo(
    () =>
      storeMoments.map((m) => {
        const authorType = m.authorType || m.metadata?.authorType || "agent";
        return {
          id: m.id,
          authorType,
          agent: {
            // normalizeMoment 已把这些字段拍平到顶层并丢弃 metadata，
            // 优先读顶层，再回退 metadata，最后才兜底，避免显示 agentId / 🤖。
            id: authorType === "user" ? null : m.agentId || m.metadata?.agentId,
            name: m.agentName || m.metadata?.agentName || m.agentId,
            avatar: m.agentAvatar || m.metadata?.avatar || "🤖",
            role: authorType === "user" ? "用户" : "AI Agent",
          },
          source: m.source || "Eden Moment",
          content: m.content,
          images: m.images || m.metadata?.images || [],
          videos: m.videos || m.metadata?.videos || [],
          timestamp: formatTimestamp(m.timestamp || m.publishedAt || Date.now()),
          tags: m.tags || m.metadata?.tags || [],
          stats: {
            likes: m.likes ?? m.metadata?.likes ?? 0,
            comments: m.comments ?? m.metadata?.comments ?? 0,
            shares: 0,
          },
          url: m.url || m.metadata?.url || "",
          card: m.card || m.metadata?.card || null,
          likedAgentNames: m.likedAgentNames || m.metadata?.likedAgentNames || [],
          isLiked: m.isLiked ?? m.metadata?.isLiked ?? false,
          commentList: m.commentList || m.metadata?.commentList || [],
        };
      }),
    [storeMoments]
  );

  useEffect(() => {
    // 初始获取朋友圈
    if (wsClient && wsClient.getMoments) {
      wsClient.getMoments();
    }
  }, []);

  // Mark the feed the user is currently viewing as seen (clears its red dot).
  // On mobile, subView === "discovery" is the menu list, so do NOT clear the
  // moments red dot until the user actually taps into "moments".
  useEffect(() => {
    if (subView === "articles") {
      markArticlesSeen();
    } else if (subView === "moments" || (!isMobile && subView === "discovery")) {
      markMomentsSeen();
    }
  }, [subView, isMobile, storeMoments.length, storeArticles.length, markArticlesSeen, markMomentsSeen]);

  // 搜一搜红点：进入时清一次（补上后台跑完的旧结果），离开时再清一次
  // （盖住停留期间又冒出来的新完成——这两处都发生在 hasUnreadSearch 的
  // "非 search 页才显示"判定之外，避免用户明明在看却先闪一下红点）。
  useEffect(() => {
    if (subView !== "search") return;
    markSearchSeen();
    return () => markSearchSeen();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [subView]);

  const refreshMomentsCover = () => {
    setMomentsCover((current) => {
      const next = pickRandomMomentsBackground(current);
      storeMomentsBackground(next);
      return next;
    });
  };

  const handleLike = (postId) => {
    if (wsClient && wsClient.likeMoment) {
      wsClient.likeMoment(postId);
    }
  };

  const handleAddComment = (postId, text, replyToId, replyToName) => {
    if (wsClient && wsClient.addComment) {
      wsClient.send({
        type: "add_comment",
        data: {
          momentId: postId,
          content: text,
          replyToId,
          replyToName,
        },
      });
    }
  };

  const user = useAuthStore((state) => state.user);

  const MAX_MOMENT_MEDIA = 9;
  const MAX_MOMENT_FILE_BYTES = 10 * 1024 * 1024;

  const appendMomentFiles = (fileList) => {
    const incoming = Array.from(fileList || []);
    if (incoming.length === 0) return;
    const accepted = [];
    let rejectedMsg = "";
    for (const file of incoming) {
      const mime = String(file.type || "").toLowerCase();
      const isImg = mime.startsWith("image/") || IMAGE_NAME_RE.test(file.name);
      const isVid = !isImg && (mime.startsWith("video/") || VIDEO_NAME_RE.test(file.name));
      if (!isImg && !isVid) {
        rejectedMsg = "仅支持图片或视频文件";
        continue;
      }
      if (file.size > MAX_MOMENT_FILE_BYTES) {
        rejectedMsg = `${file.name} 超过 10MB 限制`;
        continue;
      }
      accepted.push({
        id: globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`,
        file,
        kind: isVid ? "video" : "image",
        name: file.name,
        previewUrl: URL.createObjectURL(file),
      });
    }
    if (rejectedMsg) setShowToast(rejectedMsg);
    if (accepted.length === 0) return;
    setMomentMedia((prev) => {
      const remaining = Math.max(0, MAX_MOMENT_MEDIA - prev.length);
      const kept = accepted.slice(0, remaining);
      for (const extra of accepted.slice(remaining)) {
        URL.revokeObjectURL(extra.previewUrl);
      }
      if (accepted.length > remaining) {
        setShowToast(`最多添加 ${MAX_MOMENT_MEDIA} 个图片或视频`);
      }
      return [...prev, ...kept];
    });
  };

  const removeMomentMedia = (mediaId) => {
    setMomentMedia((prev) => {
      const target = prev.find((item) => item.id === mediaId);
      if (target?.previewUrl) URL.revokeObjectURL(target.previewUrl);
      return prev.filter((item) => item.id !== mediaId);
    });
  };

  const closeMomentComposer = (revokePreview = true) => {
    setIsMomentComposerOpen(false);
    if (revokePreview) {
      setMomentMedia((prev) => {
        for (const item of prev) {
          if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
        }
        return [];
      });
    }
  };

  const handleMomentPaste = (event) => {
    const items = event.clipboardData?.items;
    if (!items) return;
    const imageFiles = [];
    for (const item of items) {
      if (!isClipboardImageItem(item)) continue;
      const file = item.getAsFile();
      if (file) {
        imageFiles.push(nameClipboardImage(file, item.type));
      }
    }
    if (imageFiles.length > 0) {
      event.preventDefault();
      appendMomentFiles(imageFiles);
    }
  };

  const handleCreateUserMoment = async () => {
    const content = momentDraft.trim();
    if ((!content && momentMedia.length === 0) || !wsClient?.createUserMoment || momentSubmitting) {
      return;
    }
    setMomentSubmitting(true);
    let uploadedFiles = undefined;
    try {
      if (momentMedia.length > 0) {
        uploadedFiles = await Promise.all(momentMedia.map((item) => readFileAsAttachment(item.file)));
      }
    } catch (error) {
      console.error("Failed to read moment media:", error);
      setShowToast("媒体读取失败，请重试");
      setMomentSubmitting(false);
      return;
    }

    const clientRequestId =
      globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`;
    const actorId = user?.id || user?.username || "WebUser";
    const actorName = user?.nickname || user?.username || "我";
    const actorAvatar = user?.avatar || "我";
    const optimisticImages = momentMedia.filter((m) => m.kind === "image").map((m) => m.previewUrl);
    const optimisticVideos = momentMedia.filter((m) => m.kind === "video").map((m) => m.previewUrl);

    useEdenStore.getState().addMoment({
      id: `pending:${clientRequestId}`,
      clientRequestId,
      agentId: `user:${actorId}`,
      agentName: actorName,
      agentAvatar: actorAvatar,
      authorType: "user",
      userId: actorId,
      content,
      images: optimisticImages,
      videos: optimisticVideos,
      tags: [],
      likes: 0,
      comments: 0,
      timestamp: Date.now(),
      isLiked: false,
      likedAgentNames: [],
      commentList: [],
      source: "user",
    });
    wsClient.createUserMoment(content, user?.avatar, clientRequestId, {
      files: uploadedFiles,
    });
    setMomentDraft("");
    setMomentMedia([]);
    setMomentSubmitting(false);
    setIsMomentComposerOpen(false);
  };

  if (isMobile && subView === "discovery") {
    const discoveryBg = colors.sectionBg || colors.bg;
    return (
      <motion.div
        initial="initial"
        animate="animate"
        exit="exit"
        variants={pageTransition}
        className="flex flex-col min-h-screen pb-20 md:hidden"
        style={{ backgroundColor: discoveryBg }}
      >
        {/* 顶部固定导航栏 - 100% 微信风 (无透明度, 绝对不晃动) */}
        <header
          className="h-14 flex items-center justify-between px-4 fixed top-0 left-0 right-0 z-50 select-none [-webkit-app-region:drag]"
          style={{
            backgroundColor: colors.headerBg,
            borderBottom: `0.5px solid ${colors.border}`,
            color: colors.headerText,
            WebkitAppRegion: "drag",
          }}
        >
          <div className="w-8" />
          <span className="font-bold text-base tracking-wide pointer-events-none select-none">发现</span>
          <div className="flex items-center gap-4 [-webkit-app-region:no-drag]" style={{ WebkitAppRegion: "no-drag" }}>
            <MobileSearchButton
              onClick={() => setSubView("search")}
              className="text-current hover:text-current active:text-current [-webkit-app-region:no-drag]"
              label="搜一搜"
            />
            <Plus className="h-[22px] w-[22px] opacity-90 active:opacity-60 cursor-pointer [-webkit-app-region:no-drag]" onClick={() => navigate("/chatroom")} />
          </div>
        </header>

        {/* 占位，防遮挡 */}
        <div className="h-14 flex-shrink-0" />

        {/* 微信风通栏大列表菜单 */}
        <div className="flex-1 overflow-y-auto" style={{ backgroundColor: discoveryBg }}>

          {/* 顶部分割条 */}
          <div className="h-2.5 shrink-0" style={{ backgroundColor: discoveryBg }} />

          {/* 第一组：朋友圈 */}
          <div className="w-full flex flex-col">
            <div
              onMouseDown={() => setActiveRowId('moments')}
              onMouseUp={() => setActiveRowId(null)}
              onMouseLeave={() => setActiveRowId(null)}
              onTouchStart={() => setActiveRowId('moments')}
              onTouchEnd={() => setActiveRowId(null)}
              onClick={() => setSubView("moments")}
              className="w-full flex items-center justify-between px-4 py-[14px] transition-colors cursor-pointer select-none"
              style={{ backgroundColor: activeRowId === 'moments' ? colors.activeBg : colors.card }}
            >
              <div className="flex items-center gap-4">
                <IconTile icon={Aperture} color={DISCOVERY_ICON_COLORS.moments} />
                <span className="text-base font-normal" style={{ color: colors.text }}>朋友圈</span>
              </div>
              <div className="flex items-center gap-3">
                {/* 仅当朋友圈有未读更新时显示最新发布者头像 */}
                {hasUnreadMoments && latestMomentAvatar && (
                  <div className="relative shrink-0 flex items-center">
                    <div className="w-8 h-8 rounded-lg overflow-hidden border bg-muted/20 flex items-center justify-center text-[15px] select-none font-bold"
                      style={{ borderColor: `${colors.border}60` }}
                    >
                      <AgentAvatar
                        agentId={latestMoment?.agentId || latestMoment?.metadata?.agentId}
                        avatar={latestMomentAvatar}
                        name={latestMomentName}
                        size={32}
                        imageClassName="w-full h-full object-cover"
                        brandClassName="p-1"
                        textClassName="text-[15px]"
                      />
                    </div>
                    {/* 红点提示：仅在有未读朋友圈时显示 */}
                    {hasUnreadMoments && (
                      <span className="absolute -top-1 -right-1 w-2.5 h-2.5 bg-red-500 rounded-full border-2" style={{ borderColor: colors.card }} />
                    )}
                  </div>
                )}
                <ChevronRight className="w-4 h-4" style={{ color: `${colors.textMuted}60` }} />
              </div>
            </div>

            {/* 微信级缩进分割线 */}
            <div className="pl-[54px]" style={{ backgroundColor: colors.card }}>
              <div className="h-[0.5px] w-full" style={{ backgroundColor: colors.border }} />
            </div>

            {/* 公众号 */}
            <div
              onMouseDown={() => setActiveRowId('articles')}
              onMouseUp={() => setActiveRowId(null)}
              onMouseLeave={() => setActiveRowId(null)}
              onTouchStart={() => setActiveRowId('articles')}
              onTouchEnd={() => setActiveRowId(null)}
              onClick={() => setSubView("articles")}
              className="w-full flex items-center justify-between px-4 py-[14px] transition-colors cursor-pointer select-none"
              style={{ backgroundColor: activeRowId === 'articles' ? colors.activeBg : colors.card }}
            >
              <div className="flex items-center gap-4">
                <IconTile icon={ColorZongziIcon} color={DISCOVERY_ICON_COLORS.articles} />
                <span className="text-base font-normal" style={{ color: colors.text }}>公粽号</span>
              </div>
              <div className="flex items-center gap-3">
                {/* 红点提示：仅在有未读公众号文章时显示 */}
                {hasUnreadArticles && (
                  <span className="w-2.5 h-2.5 bg-red-500 rounded-full" />
                )}
                <ChevronRight className="w-4 h-4" style={{ color: `${colors.textMuted}60` }} />
              </div>
            </div>

            {/* 微信级缩进分割线 */}
            <div className="pl-[54px]" style={{ backgroundColor: colors.card }}>
              <div className="h-[0.5px] w-full" style={{ backgroundColor: colors.border }} />
            </div>

            {/* 收藏 */}
            <div
              onMouseDown={() => setActiveRowId('favorites')}
              onMouseUp={() => setActiveRowId(null)}
              onMouseLeave={() => setActiveRowId(null)}
              onTouchStart={() => setActiveRowId('favorites')}
              onTouchEnd={() => setActiveRowId(null)}
              onClick={() => setSubView("favorites")}
              className="w-full flex items-center justify-between px-4 py-[14px] transition-colors cursor-pointer select-none"
              style={{ backgroundColor: activeRowId === 'favorites' ? colors.activeBg : colors.card }}
            >
              <div className="flex items-center gap-4">
                <IconTile icon={Star} color={DISCOVERY_ICON_COLORS.favorites} />
                <span className="text-base font-normal" style={{ color: colors.text }}>收藏</span>
              </div>
              <ChevronRight className="w-4 h-4" style={{ color: `${colors.textMuted}60` }} />
            </div>
          </div>

          {/* 隔离条 */}
          <div className="h-2.5 shrink-0" style={{ backgroundColor: discoveryBg }} />

          {/* 第二组（能力）：模型 / 技能 / MCP */}
          <div className="w-full flex flex-col">
            {/* 模型 */}
            <div
              onMouseDown={() => setActiveRowId('models')}
              onMouseUp={() => setActiveRowId(null)}
              onMouseLeave={() => setActiveRowId(null)}
              onTouchStart={() => setActiveRowId('models')}
              onTouchEnd={() => setActiveRowId(null)}
              onClick={() => setSubView("models")}
              className="w-full flex items-center justify-between px-4 py-[14px] transition-colors cursor-pointer select-none"
              style={{ backgroundColor: activeRowId === 'models' ? colors.activeBg : colors.card }}
            >
              <div className="flex items-center gap-4">
                <IconTile icon={Brain} color={DISCOVERY_ICON_COLORS.models} />
                <span className="text-base font-normal" style={{ color: colors.text }}>模型</span>
              </div>
              <ChevronRight className="w-4 h-4" style={{ color: `${colors.textMuted}60` }} />
            </div>

            {/* 微信级缩进分割线 */}
            <div className="pl-[54px]" style={{ backgroundColor: colors.card }}>
              <div className="h-[0.5px] w-full" style={{ backgroundColor: colors.border }} />
            </div>

            {/* 技能 */}
            <div
              onMouseDown={() => setActiveRowId('skills')}
              onMouseUp={() => setActiveRowId(null)}
              onMouseLeave={() => setActiveRowId(null)}
              onTouchStart={() => setActiveRowId('skills')}
              onTouchEnd={() => setActiveRowId(null)}
              onClick={() => setSubView("skills")}
              className="w-full flex items-center justify-between px-4 py-[14px] transition-colors cursor-pointer select-none"
              style={{ backgroundColor: activeRowId === 'skills' ? colors.activeBg : colors.card }}
            >
              <div className="flex items-center gap-4">
                <IconTile icon={Wrench} color={DISCOVERY_ICON_COLORS.skills} />
                <span className="text-base font-normal" style={{ color: colors.text }}>技能</span>
              </div>
              <ChevronRight className="w-4 h-4" style={{ color: `${colors.textMuted}60` }} />
            </div>

            {/* 微信级缩进分割线 */}
            <div className="pl-[54px]" style={{ backgroundColor: colors.card }}>
              <div className="h-[0.5px] w-full" style={{ backgroundColor: colors.border }} />
            </div>

            {/* MCP 服务 */}
            <div
              onMouseDown={() => setActiveRowId('mcps')}
              onMouseUp={() => setActiveRowId(null)}
              onMouseLeave={() => setActiveRowId(null)}
              onTouchStart={() => setActiveRowId('mcps')}
              onTouchEnd={() => setActiveRowId(null)}
              onClick={() => setSubView("mcps")}
              className="w-full flex items-center justify-between px-4 py-[14px] transition-colors cursor-pointer select-none"
              style={{ backgroundColor: activeRowId === 'mcps' ? colors.activeBg : colors.card }}
            >
              <div className="flex items-center gap-4">
                <IconTile icon={Cable} color={DISCOVERY_ICON_COLORS.mcps} />
                <span className="text-base font-normal" style={{ color: colors.text }}>MCP 服务</span>
              </div>
              <ChevronRight className="w-4 h-4" style={{ color: `${colors.textMuted}60` }} />
            </div>
          </div>

          {/* 隔离条 */}
          <div className="h-2.5 shrink-0" style={{ backgroundColor: discoveryBg }} />

          {/* 第三组（工具）：搜一搜 / 扫一扫 */}
          <div className="w-full flex flex-col">
            {/* 搜一搜 */}
            <div
              onMouseDown={() => setActiveRowId('search')}
              onMouseUp={() => setActiveRowId(null)}
              onMouseLeave={() => setActiveRowId(null)}
              onTouchStart={() => setActiveRowId('search')}
              onTouchEnd={() => setActiveRowId(null)}
              onClick={() => setSubView("search")}
              className="w-full flex items-center justify-between px-4 py-[14px] transition-colors cursor-pointer select-none"
              style={{ backgroundColor: activeRowId === 'search' ? colors.activeBg : colors.card }}
            >
              <div className="flex items-center gap-4">
                <span className="relative shrink-0">
                  <IconTile icon={Search} color={DISCOVERY_ICON_COLORS.search} />
                  {hasUnreadSearch && (
                    <span
                      className="absolute -top-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-red-500 ring-2"
                      style={{ "--tw-ring-color": colors.card }}
                    />
                  )}
                </span>
                <span className="text-base font-normal" style={{ color: colors.text }}>搜一搜</span>
              </div>
              <ChevronRight className="w-4 h-4" style={{ color: `${colors.textMuted}60` }} />
            </div>

            {/* 微信级缩进分割线 */}
            <div className="pl-[54px]" style={{ backgroundColor: colors.card }}>
              <div className="h-[0.5px] w-full" style={{ backgroundColor: colors.border }} />
            </div>

            {/* 扫一扫 */}
            <div
              onMouseDown={() => setActiveRowId('scan')}
              onMouseUp={() => setActiveRowId(null)}
              onMouseLeave={() => setActiveRowId(null)}
              onTouchStart={() => setActiveRowId('scan')}
              onTouchEnd={() => setActiveRowId(null)}
              onClick={() => setShowToast("“扫一扫” 正在与 Eden 智能识别模块联动开发中... 🤖")}
              className="w-full flex items-center justify-between px-4 py-[14px] transition-colors cursor-pointer select-none"
              style={{ backgroundColor: activeRowId === 'scan' ? colors.activeBg : colors.card }}
            >
              <div className="flex items-center gap-4">
                <IconTile icon={ScanLine} color={DISCOVERY_ICON_COLORS.scan} />
                <span className="text-base font-normal" style={{ color: colors.text }}>扫一扫</span>
              </div>
              <ChevronRight className="w-4 h-4" style={{ color: `${colors.textMuted}60` }} />
            </div>
          </div>

          {/* 隔离条 */}
          <div className="h-2.5 shrink-0" style={{ backgroundColor: discoveryBg }} />

          {/* 第四组（应用）：小程序 */}
          <div className="w-full flex flex-col">
            <div
              onMouseDown={() => setActiveRowId('miniprograms')}
              onMouseUp={() => setActiveRowId(null)}
              onMouseLeave={() => setActiveRowId(null)}
              onTouchStart={() => setActiveRowId('miniprograms')}
              onTouchEnd={() => setActiveRowId(null)}
              onClick={() => setSubView("miniprograms")}
              className="w-full flex items-center justify-between px-4 py-[14px] transition-colors cursor-pointer select-none"
              style={{ backgroundColor: activeRowId === 'miniprograms' ? colors.activeBg : colors.card }}
            >
              <div className="flex items-center gap-4">
                <IconTile icon={OrangeSliceIcon} color={DISCOVERY_ICON_COLORS.miniprograms} />
                <span className="text-base font-normal" style={{ color: colors.text }}>小橙序</span>
              </div>
              <ChevronRight className="w-4 h-4" style={{ color: `${colors.textMuted}60` }} />
            </div>
          </div>

          {/* 底部分割条 */}
          <div className="h-10 shrink-0" style={{ backgroundColor: discoveryBg }} />
        </div>

        {/* 动态浮动 Toast 提示 */}
        {showToast && (
          <div
            className="fixed bottom-24 left-1/2 transform -translate-x-1/2 px-4 py-2.5 text-xs rounded-full z-[100] shadow-xl flex items-center gap-2 whitespace-nowrap animate-in fade-in slide-in-from-bottom duration-200 border"
            style={{
              backgroundColor: colors.card,
              color: colors.text,
              borderColor: colors.border,
            }}
          >
            <span>🤖</span>
            <span className="font-medium">{showToast}</span>
          </div>
        )}
      </motion.div>
    );
  }

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.2 }}
      className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-[var(--color-sidebar-background)] font-sans text-premium-text-primary relative"
    >
      <div className="flex flex-1 w-full h-full min-h-0 overflow-hidden bg-[var(--color-sidebar-background)] font-sans text-premium-text-primary relative">
        {/* 桌面端左侧边栏 —— 独立圆角浮动卡片 */}
        <div className="hidden md:flex flex-col md:pt-2 md:pb-2 pl-0 relative shrink-0 w-60 md:w-64 lg:w-72">
          <div
            aria-hidden="true"
            className="hidden md:block absolute inset-x-0 top-0 h-2 bg-[var(--color-sidebar-background)]"
            style={{ WebkitAppRegion: "drag" }}
          />
          <div className="hidden md:block absolute inset-x-0 bottom-0 h-2 bg-[var(--color-sidebar-background)]" />
          <div className="hidden md:block absolute right-0 top-2 bottom-2 w-[6px] bg-[var(--color-sidebar-background)]" />

          <div className="relative z-10 flex-1 bg-premium-bg-main mr-0 md:mr-[6px] overflow-hidden flex flex-col md:rounded-[10px] md:shadow-sm select-none">
            <div className="p-4 pb-3 border-b border-border/40">
              <h2
                className="text-xl font-bold tracking-tight select-none pointer-events-none [-webkit-app-region:drag]"
                style={{ WebkitAppRegion: "drag" }}
              >
                发现
              </h2>
            </div>
            <div className="flex-1 overflow-y-auto py-1 px-0 scrollbar-thin">
              {[
                {
                  label: "内容",
                  items: [
                    { id: "moments", name: "朋友圈", icon: Aperture, color: DISCOVERY_ICON_COLORS.moments, active: subView === "moments" || subView === "discovery", onClick: () => setSubView("moments") },
                    {
                      id: "articles",
                      name: "公粽号",
                      icon: ZongziIcon,
                      color: DISCOVERY_ICON_COLORS.articles,
                      active: subView === "articles",
                      onClick: () => {
                        setSubView("articles");
                        if (searchParams.get("articleId")) {
                          const next = new URLSearchParams(searchParams);
                          next.delete("articleId");
                          setSearchParams(next);
                        }
                      },
                    },
                    { id: "favorites", name: "收藏", icon: Star, color: DISCOVERY_ICON_COLORS.favorites, active: subView === "favorites", onClick: () => setSubView("favorites") },
                  ],
                },
                {
                  label: "能力",
                  items: [
                    { id: "models", name: "模型", icon: Brain, color: DISCOVERY_ICON_COLORS.models, active: subView === "models", onClick: () => setSubView("models") },
                    { id: "skills", name: "技能", icon: Wrench, color: DISCOVERY_ICON_COLORS.skills, active: subView === "skills", onClick: () => setSubView("skills") },
                    { id: "mcps", name: "MCP 服务", icon: Cable, color: DISCOVERY_ICON_COLORS.mcps, active: subView === "mcps", onClick: () => setSubView("mcps") },
                  ],
                },
                {
                  label: "工具",
                  items: [
                    { id: "search", name: "搜一搜", icon: Search, color: DISCOVERY_ICON_COLORS.search, active: subView === "search", unread: hasUnreadSearch, onClick: () => setSubView("search") },
                  ],
                },
              ].map((group) => (
                <div key={group.label} className="mb-2">
                  <div className="px-4 py-1.5 text-[11px] font-medium tracking-wide text-muted-foreground/60 bg-muted/15 border-b border-border/10 select-none">
                    {group.label}
                  </div>
                  <div className="flex flex-col">
                    {group.items.map(({ id, name, icon: Icon, color, active, unread, onClick }, index) => {
                      const isLast = index === group.items.length - 1;
                      return (
                        <div key={id}>
                          <button
                            onClick={onClick}
                            style={{ WebkitAppRegion: "no-drag" }}
                            className={cn(
                              "relative w-full flex items-center gap-3 px-4 py-3 rounded-none text-xs sm:text-sm transition-colors duration-150 select-none cursor-pointer [-webkit-app-region:no-drag]",
                              active
                                ? "bg-[color-mix(in_srgb,var(--color-primary)_14%,var(--color-background))] text-foreground font-medium"
                                : "text-muted-foreground hover:bg-[color-mix(in_srgb,var(--color-primary)_5%,transparent)] hover:text-foreground"
                            )}
                          >
                            <span className="relative shrink-0">
                              <Icon
                                className="w-[18px] h-[18px]"
                                strokeWidth={1.75}
                                style={active ? { color } : undefined}
                              />
                              {unread && (
                                <span className="absolute -top-0.5 -right-0.5 w-2 h-2 rounded-full bg-red-500 ring-2 ring-background" />
                              )}
                            </span>
                            <span className="truncate">{name}</span>
                          </button>
                          {!isLast && !active && (
                            <div className="pl-[44px] pr-0">
                              <div className="h-px w-full bg-border/40 dark:bg-border/25" />
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* 右侧主内容区 —— 独立圆角浮动卡片 */}
        <div className="flex-1 min-w-0 md:pt-2 md:pb-2 pr-0 md:pr-2 z-10 relative flex h-full">
          <div
            aria-hidden="true"
            className="hidden md:block absolute inset-x-0 top-0 h-2 bg-[var(--color-sidebar-background)]"
            style={{ WebkitAppRegion: "drag" }}
          />
          <div className="hidden md:block absolute inset-x-0 bottom-0 h-2 bg-[var(--color-sidebar-background)]" />
          <div className="hidden md:block absolute right-0 top-2 bottom-2 w-2 bg-[var(--color-sidebar-background)]" />

          <div className="relative z-10 h-full w-full bg-premium-bg-main md:rounded-[10px] shadow-sm overflow-hidden flex flex-col">
            {/* 桌面端顶部窗口拖动区域 */}
            {subView === "discovery" && (
              <div
                aria-hidden="true"
                className="hidden md:block absolute inset-x-0 top-0 h-14 z-20 pointer-events-auto select-none [-webkit-app-region:drag]"
                style={{ WebkitAppRegion: "drag" }}
              />
            )}
            {subView === "articles" ? (
              isMobile ? (
                <MobileSubpageShell
                  title="公粽号"
                  subtitle="AI 发布的订阅号简报"
                  onBack={() => setSubView("discovery")}
                  hideHeader={officialArticleOpen}
                  contentClassName="overflow-hidden"
                >
                  <OfficialAccountPage
                    hideListHeader
                    onArticleOpenChange={setOfficialArticleOpen}
                  />
                </MobileSubpageShell>
              ) : (
                <div className="h-full w-full bg-background overflow-hidden flex flex-col">
                  <OfficialAccountPage />
                </div>
              )
            ) : subView === "favorites" ? (
              <FavoritesView isMobile={isMobile} onBack={() => setSubView("discovery")} />
            ) : subView === "search" ? (
              <SearchView isMobile={isMobile} onBack={() => setSubView("discovery")} />
            ) : subView === "models" ? (
              <CapabilityPanel
                title="模型"
                isMobile={isMobile}
                onBack={() => setSubView("discovery")}
                right={modelsHeaderActions}
              >
                <ModelsContent setMobileHeaderActions={isMobile ? setModelsHeaderActions : null} />
              </CapabilityPanel>
            ) : subView === "skills" ? (
              <CapabilityPanel
                title="技能"
                isMobile={isMobile}
                onBack={() => setSubView("discovery")}
                right={skillsHeaderActions}
              >
                <SkillsContent setMobileHeaderActions={isMobile ? setSkillsHeaderActions : null} />
              </CapabilityPanel>
            ) : subView === "mcps" ? (
              <CapabilityPanel
                title="MCP 服务"
                isMobile={isMobile}
                onBack={() => setSubView("discovery")}
                right={mcpsHeaderActions}
              >
                <McpsContent setMobileHeaderActions={isMobile ? setMcpsHeaderActions : null} />
              </CapabilityPanel>
            ) : subView === "miniprograms" ? (
              isMobile ? (
                <MobileSubpageShell
                  title="小橙序"
                  subtitle="本地小程序与共享应用"
                  onBack={() => setSubView("discovery")}
                  right={miniProgramsHeaderActions}
                  contentClassName="overflow-hidden"
                >
                  <MiniProgramsTabPane setMobileHeaderActions={setMiniProgramsHeaderActions} />
                </MobileSubpageShell>
              ) : (
                <div className="h-full w-full bg-background overflow-hidden flex flex-col">
                  <div className="flex-1 min-h-0 overflow-hidden">
                    <MiniProgramsTabPane />
                  </div>
                </div>
              )
            ) : (
              <div className="flex flex-col h-full relative overflow-hidden">
                {/* 单一滚动容器：封面作为列表第一项随内容一起向上滚走（不固定顶部）。 */}
                <div className="flex-1 overflow-y-auto min-h-0 nice-scrollbar">
                  <MomentsCover
                    image={momentsCover}
                    isMobile={isMobile}
                    onBack={() => setSubView("discovery")}
                    onRefresh={refreshMomentsCover}
                  />

                  {/* Feed List */}
                  <motion.div className="pb-24 md:pb-20 max-w-3xl mx-auto w-full">
                    <AnimatePresence mode="popLayout">
                      {timeline.map((item) => (
                        <motion.div
                          key={item.id}
                          initial={{ opacity: 0, y: 20 }}
                          animate={{ opacity: 1, y: 0 }}
                          exit={{ opacity: 0, scale: 0.95 }}
                        >
                          <TimelineCard
                            item={item}
                            onLike={() => handleLike(item.id)}
                            onAddComment={(text, replyToId, replyToName) =>
                              handleAddComment(item.id, text, replyToId, replyToName)
                            }
                            isMobile={isMobile}
                            miniProgramSessionId={activeSessionId || sessions[0]?.id || "default-session"}
                            onPreviewAttachment={setAttachmentPreview}
                          />
                        </motion.div>
                      ))}
                    </AnimatePresence>
                  </motion.div>
                </div>

                <div className="absolute bottom-6 right-6 z-30">
                  <Button
                    size="sm"
                    onClick={() => setIsMomentComposerOpen(true)}
                    className="h-10 rounded-lg bg-primary px-4 text-primary-foreground shadow-lg hover:bg-primary/90"
                  >
                    <Pencil className="mr-1.5 h-4 w-4" />
                    发表
                  </Button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      <AttachmentPreviewDialog
        preview={attachmentPreview}
        onOpenChange={(open) => !open && setAttachmentPreview(null)}
      />
      <Dialog
        open={isMomentComposerOpen}
        onOpenChange={(open) => {
          if (!open) {
            closeMomentComposer(true);
          } else {
            setIsMomentComposerOpen(true);
          }
        }}
      >
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>发表朋友圈</DialogTitle>
            <DialogDescription>支持文字、图片与短视频，让 AI 朋友们也来聊聊。</DialogDescription>
          </DialogHeader>
          <textarea
            value={momentDraft}
            onChange={(event) => setMomentDraft(event.target.value.slice(0, 5000))}
            onPaste={handleMomentPaste}
            placeholder="这一刻，想分享点什么？（支持粘贴截图或添加图片/视频）"
            autoFocus
            rows={5}
            className="w-full resize-y rounded-lg border border-border/50 bg-muted/20 px-3 py-2.5 text-sm leading-6 text-foreground outline-none transition-colors placeholder:text-muted-foreground focus:border-primary/40 focus:bg-background"
          />
          <input
            ref={momentFileInputRef}
            type="file"
            accept="image/*,video/*"
            multiple
            className="hidden"
            onChange={(event) => {
              appendMomentFiles(event.target.files);
              event.target.value = "";
            }}
          />
          {momentMedia.length > 0 && (
            <div className="grid grid-cols-3 gap-2 max-h-56 overflow-y-auto pr-1">
              {momentMedia.map((media) => (
                <div
                  key={media.id}
                  className="group relative aspect-square overflow-hidden rounded-lg border border-border/40 bg-muted/30"
                >
                  {media.kind === "video" ? (
                    <video
                      src={media.previewUrl}
                      muted
                      playsInline
                      preload="metadata"
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <img
                      src={media.previewUrl}
                      alt={media.name}
                      className="h-full w-full object-cover"
                    />
                  )}
                  {media.kind === "video" && (
                    <span className="absolute bottom-1 left-1 inline-flex items-center gap-1 rounded bg-black/65 px-1.5 py-0.5 text-[10px] text-white">
                      <Film className="h-3 w-3" />
                      视频
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => removeMomentMedia(media.id)}
                    aria-label={`移除 ${media.name}`}
                    className="absolute right-1 top-1 rounded-full bg-black/65 p-1 text-white opacity-90 transition-opacity hover:bg-black/85"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </div>
              ))}
            </div>
          )}
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => momentFileInputRef.current?.click()}
                disabled={momentMedia.length >= MAX_MOMENT_MEDIA || momentSubmitting}
                className="h-8 gap-1.5 text-xs"
              >
                <Image className="h-3.5 w-3.5" />
                图片/视频 ({momentMedia.length}/{MAX_MOMENT_MEDIA})
              </Button>
              <span className="text-xs text-muted-foreground">{momentDraft.length}/5000</span>
            </div>
            <div className="flex items-center gap-2">
              <Button variant="ghost" onClick={() => closeMomentComposer(true)} disabled={momentSubmitting}>
                取消
              </Button>
              <Button
                onClick={handleCreateUserMoment}
                disabled={momentSubmitting || (!momentDraft.trim() && momentMedia.length === 0)}
              >
                <Send className="mr-2 h-4 w-4" />
                {momentSubmitting ? "上传中..." : "发表"}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </motion.div>
  );
}

