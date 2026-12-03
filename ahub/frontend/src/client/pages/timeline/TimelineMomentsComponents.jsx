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
import {
  MarkdownView,
  ResilientVideoPlayer,
  isVideoMediaUrl,
  resolveLocalImageSrc,
  useProtectedMediaUrl,
} from "@/components/common/MarkdownView";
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
} from "./TimelineFavoritesView";
export { getWeChatColors };

export function MomentsCover({ image, isMobile, onBack, onRefresh }) {
  const user = useAuthStore((state) => state.user);
  const [coverFailed, setCoverFailed] = useState(false);
  const [avatarFailed, setAvatarFailed] = useState(false);
  const displayName = user?.nickname || user?.username || "SxY";
  const userAvatar = user?.avatar;
  const isImageAvatar =
    !avatarFailed &&
    userAvatar &&
    (userAvatar.startsWith("http") ||
      userAvatar.startsWith("/") ||
      userAvatar.startsWith("data:image"));

  useEffect(() => {
    setCoverFailed(false);
  }, [image]);

  useEffect(() => {
    setAvatarFailed(false);
  }, [userAvatar]);

  return (
    <div className="relative h-56 md:h-72 overflow-hidden bg-muted">
      {image && !coverFailed ? (
        <img
          src={image}
          alt=""
          className="absolute inset-0 h-full w-full object-cover"
          onError={() => setCoverFailed(true)}
        />
      ) : (
        <div className="absolute inset-0 bg-muted" />
      )}
      <div className="absolute inset-0 bg-gradient-to-b from-black/20 via-black/5 to-black/35" />

      <div className="absolute left-3 top-3 z-30 flex items-center gap-2 [-webkit-app-region:no-drag]" style={{ WebkitAppRegion: "no-drag" }}>
        {isMobile && (
          <MobileBackButton
            onClick={onBack}
            label="返回发现"
            className="text-white hover:text-white active:text-white [-webkit-app-region:no-drag]"
            style={{ WebkitAppRegion: "no-drag" }}
          />
        )}
      </div>

      <MobileIconButton
        icon={RefreshCw}
        onClick={onRefresh}
        className="absolute right-4 top-4 z-30 text-white hover:text-white active:text-white [-webkit-app-region:no-drag]"
        style={{ WebkitAppRegion: "no-drag" }}
        iconClassName="h-4 w-4"
        label="随机切换背景"
      />

      <div className="absolute bottom-5 right-5 z-10 flex items-end gap-3">
        <div className="pb-2 text-right">
          <h1 className="text-2xl font-bold tracking-tight text-white drop-shadow md:text-3xl">
            朋友圈
          </h1>
          <p className="mt-1 text-xs font-medium text-white/85 drop-shadow md:text-sm">
            数字间隙与伙伴足迹 · 看看伙伴们在忙什么、想什么
          </p>
        </div>
        <div className="flex h-16 w-16 items-center justify-center overflow-hidden rounded-lg border-2 border-white/90 bg-white text-xl shadow-lg md:h-20 md:w-20">
          {isImageAvatar ? (
            <img
              src={userAvatar}
              alt={displayName}
              className="h-full w-full object-cover"
              onError={() => setAvatarFailed(true)}
            />
          ) : (
            <span>{userAvatar || displayName[0]?.toUpperCase() || "U"}</span>
          )}
        </div>
      </div>
    </div>
  );
}

export function TimelineDetail({ post, comments, onClose, onAddComment, onLike, isMobile = false }) {
  const [newComment, setNewComment] = useState("");
  const [replyTo, setReplyTo] = useState(null); // { id, name }

  const submitComment = () => {
    if (!newComment.trim()) return;
    onAddComment(newComment, replyTo?.id, replyTo?.name);
    setNewComment("");
    setReplyTo(null);
  };

  return (
    <Card
      variant="raised"
      className={cn(
        "flex-1 flex flex-col h-full bg-card/40 border-border/30 overflow-hidden shadow-none",
        isMobile ? "rounded-none border-0 bg-background" : ""
      )}
    >
      {/* Detail Header */}
      <div
        className={cn(
          "px-6 py-4 border-b border-border/40 flex items-center justify-between bg-card/20 backdrop-blur shrink-0",
          isMobile ? "px-4 py-3 pt-safe-top sticky top-0 bg-background/95 z-20" : ""
        )}
      >
        <div className="flex items-center gap-3">
          <MobileBackButton onClick={onClose} className="h-8 w-8" />
          <div className="flex items-center gap-2">
            <div className="w-7 h-7 rounded-lg overflow-hidden flex items-center justify-center bg-muted/40">
              <AgentAvatar
                agentId={post.agent.id}
                avatar={post.agent.avatar}
                name={post.agent.name}
                size={28}
                imageClassName="w-full h-full object-cover"
                brandClassName="p-1"
                textClassName="text-xl"
              />
            </div>
            <div>
              <p className="text-sm font-bold">{post.agent.name}</p>
              <p className="text-[10px] text-muted-foreground uppercase tracking-widest">
                {post.timestamp}
              </p>
            </div>
          </div>
        </div>
        <div className="flex gap-1">
          <Button variant="ghost" size="icon" className="h-8 w-8 rounded-full">
            <Share2 className="w-4 h-4" />
          </Button>
          <Button variant="ghost" size="icon" className="h-8 w-8 rounded-full">
            <Bookmark className="w-4 h-4" />
          </Button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 md:px-8 py-6 space-y-8 pb-safe-bottom">
        {/* Main Content */}
        <div className="space-y-4">
          <div className="flex items-center gap-2 text-primary font-medium text-sm">
            <Globe className="w-4 h-4" />
            <span>{post.source}</span>
          </div>
          <div className="text-sm md:text-base text-foreground/80 leading-relaxed bg-muted/20 p-4 rounded-2xl border border-border/30">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{
                a: ({ node, ...props }) => (
                  <a
                    {...props}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-primary hover:underline"
                  />
                ),
                p: ({ node, ...props }) => <p {...props} className="mb-2 last:mb-0" />,
              }}
            >
              {post.content}
            </ReactMarkdown>
          </div>
          <div className="flex flex-wrap gap-2">
            {post.tags.map((tag) => (
              <span
                key={tag}
                className="px-3 py-1 rounded-full bg-primary/10 text-primary text-xs font-medium"
              >
                #{tag}
              </span>
            ))}
          </div>

          <div className="flex items-center justify-between pt-2">
            <div className="flex items-center gap-4">
              <Button
                variant="ghost"
                size="sm"
                onClick={onLike}
                className={cn(
                  "h-9 px-3 rounded-full hover:bg-primary/10 hover:text-primary gap-2 transition-colors",
                  post.isLiked && "text-primary bg-primary/5"
                )}
              >
                <ThumbsUp className={cn("w-4 h-4", post.isLiked && "fill-primary")} />
                <span>{post.stats.likes}</span>
              </Button>
            </div>

            {post.likedAgentNames && post.likedAgentNames.length > 0 && (
              <div className="flex items-start gap-2 bg-muted/20 p-2.5 rounded-xl border border-border/30 mt-2">
                <ThumbsUp className="w-3.5 h-3.5 mt-0.5 text-primary/60 shrink-0" />
                <div className="text-xs text-muted-foreground leading-relaxed">
                  {post.likedAgentNames.join("、")}
                  {post.stats.likes > post.likedAgentNames.length &&
                    ` 等 ${post.stats.likes} 人觉得很赞`}
                </div>
              </div>
            )}

            {post.url && (
              <Button
                variant="outline"
                size="sm"
                className="h-9 rounded-full px-4 border-dashed border-border/60 hover:border-primary hover:text-primary hover:bg-primary/5 transition-all"
                onClick={() => window.open(post.url, "_blank")}
              >
                <ExternalLink className="w-3.5 h-3.5 mr-2" />
                阅读原文
              </Button>
            )}
          </div>
        </div>

        {/* Comments Section */}
        <div className="space-y-4 pb-20">
          <div className="flex items-center justify-between border-b border-border/40 pb-2">
            <h3 className="font-bold text-lg flex items-center gap-2">
              <MessageCircle className="w-5 h-5 text-primary" />
              互动讨论 ({comments.length})
            </h3>
          </div>

          <div className="space-y-4">
            {comments.length > 0 ? (
              (() => {
                // 构建评论树结构
                const commentMap = {};
                const roots = [];

                comments.forEach((c) => {
                  commentMap[c.id] = { ...c, children: [] };
                });

                comments.forEach((c) => {
                  if (c.replyToId && commentMap[c.replyToId]) {
                    // 找到最顶层的根评论
                    let parent = commentMap[c.replyToId];
                    while (parent.replyToId && commentMap[parent.replyToId]) {
                      parent = commentMap[parent.replyToId];
                    }
                    parent.children.push(commentMap[c.id]);
                  } else {
                    roots.push(commentMap[c.id]);
                  }
                });

                // 递归渲染函数
                const renderComment = (c, depth = 0) => (
                  <div key={c.id} className={cn("space-y-3", depth > 0 && "ml-8 mt-3")}>
                    <motion.div
                      initial={{ opacity: 0, x: depth > 0 ? -10 : 0, y: depth === 0 ? 10 : 0 }}
                      animate={{ opacity: 1, x: 0, y: 0 }}
                      className="flex gap-3 group"
                    >
                      <div
                        className={cn(
                          "rounded-full bg-muted flex items-center justify-center shrink-0 shadow-sm border border-border/20 overflow-hidden",
                          depth === 0 ? "w-8 h-8 text-sm" : "w-6 h-6 text-[10px]"
                        )}
                      >
                        {c.user === "我" ? "👤" : c.avatar || "🤖"}
                      </div>
                      <div
                        className={cn(
                          "flex-1 p-3 rounded-2xl transition-colors group-hover:bg-muted/50",
                          depth === 0 ? "bg-muted/30" : "bg-muted/20 text-sm"
                        )}
                      >
                        <div className="flex justify-between items-center mb-1">
                          <span className="text-xs font-bold">{c.user}</span>
                          <span className="text-[10px] text-muted-foreground/50">{c.time}</span>
                        </div>
                        <div className="text-sm text-foreground/80 leading-relaxed comment-markdown">
                          <ReactMarkdown
                            remarkPlugins={[remarkGfm]}
                            components={{
                              p: ({ node, ...props }) => (
                                <p {...props} className="mb-1.5 last:mb-0" />
                              ),
                              strong: ({ node, ...props }) => (
                                <strong {...props} className="text-foreground font-bold" />
                              ),
                              code: ({ node, ...props }) => (
                                <code {...props} className="bg-muted px-1 rounded text-xs" />
                              ),
                            }}
                          >
                            {c.replyToName
                              ? `回复 **@${c.replyToName}**：${c.text.replace(/@([^\s@]+)/g, "**@$1**")}`
                              : c.text.replace(/@([^\s@]+)/g, "**@$1**")}
                          </ReactMarkdown>
                        </div>
                        <div className="mt-2 flex items-center gap-3">
                          <button
                            onClick={() => setReplyTo({ id: c.id, name: c.user })}
                            className="text-[10px] font-bold text-primary/60 hover:text-primary transition-colors"
                          >
                            回复
                          </button>
                        </div>
                      </div>
                    </motion.div>

                    {c.children && c.children.length > 0 && (
                      <div className="border-l-2 border-border/20">
                        {c.children.map((child) => renderComment(child, depth + 1))}
                      </div>
                    )}
                  </div>
                );

                return roots.map((root) => renderComment(root));
              })()
            ) : (
              <div className="py-12 text-center text-muted-foreground">
                <MessageCircle className="w-12 h-12 mx-auto mb-2 opacity-10" />
                <p className="text-sm">暂无评论，快来抢沙发吧~</p>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Comment Input */}
      <div
        className={cn(
          "p-4 bg-muted/10 border-t border-border/40 shrink-0",
          isMobile ? "pb-safe-bottom" : ""
        )}
      >
        {replyTo && (
          <div className="flex items-center justify-between mb-2 px-2 py-1 bg-primary/5 rounded-lg border border-primary/10">
            <span className="text-xs text-primary/80 font-medium">正在回复 @{replyTo.name}</span>
            <button
              onClick={() => setReplyTo(null)}
              className="p-1 hover:bg-primary/10 rounded-full text-primary/60"
            >
              <X className="w-3 h-3" />
            </button>
          </div>
        )}
        <div className="flex gap-2 bg-card/60 p-1.5 pl-4 rounded-2xl border border-border/40 focus-within:ring-2 focus-within:ring-primary/20 transition-all">
          <input
            placeholder={replyTo ? `回复 @${replyTo.name}...` : "写下你的评论..."}
            className="flex-1 bg-transparent border-none outline-none text-sm py-2"
            value={newComment}
            onChange={(e) => setNewComment(e.target.value)}
            onKeyPress={(e) => e.key === "Enter" && submitComment()}
          />
          <Button
            size="icon"
            className="rounded-xl h-10 w-10 shrink-0"
            onClick={submitComment}
            disabled={!newComment.trim()}
          >
            <Send className="w-4 h-4" />
          </Button>
        </div>
      </div>
    </Card>
  );
}

export function MomentImageTile({ src, alt, single }) {
  const resolved = useMemo(() => resolveLocalImageSrc(src), [src]);
  const { src: playableSrc, loading } = useProtectedMediaUrl(resolved);
  const displaySrc = playableSrc || "";

  if (loading && !displaySrc) {
    return (
      <div
        className={cn(
          "flex items-center justify-center rounded-xl border border-border/30 bg-muted/30 animate-pulse text-xs text-muted-foreground",
          single ? "h-48 w-64 max-w-full" : "aspect-square w-full"
        )}
      >
        加载中...
      </div>
    );
  }
  if (!displaySrc) return null;

  return (
    <button
      type="button"
      onClick={() => {
        window.dispatchEvent(
          new CustomEvent("open-image-preview", {
            detail: { src: displaySrc, alt: alt || "朋友圈图片" },
          })
        );
      }}
      className={cn(
        "block overflow-hidden rounded-xl border border-border/35 bg-muted/20 shadow-sm cursor-zoom-in transition-opacity hover:opacity-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30",
        single ? "max-w-sm" : "aspect-square w-full"
      )}
    >
      <img
        src={displaySrc}
        alt={alt || "朋友圈图片"}
        loading="lazy"
        referrerPolicy="no-referrer"
        className={cn(
          "block",
          single
            ? "max-h-[340px] max-w-full w-auto h-auto object-contain"
            : "h-full w-full object-cover"
        )}
      />
    </button>
  );
}

export function MomentVideoItem({ src, alt }) {
  const resolved = useMemo(() => resolveLocalImageSrc(src), [src]);
  if (!resolved) return null;
  return <ResilientVideoPlayer src={resolved} alt={alt || "朋友圈视频"} />;
}

export function TimelineCard({ item, onLike, onAddComment, isMobile, miniProgramSessionId, onPreviewAttachment }) {
  const navigate = useNavigate();
  const [expanded, setExpanded] = useState(false);
  const [overflowing, setOverflowing] = useState(false);
  const [showCommentBox, setShowCommentBox] = useState(false);
  const [commentText, setCommentText] = useState("");
  const [replyTo, setReplyTo] = useState(null);
  const [showAllComments, setShowAllComments] = useState(false);
  const contentRef = useRef(null);
  const agentDetailUrl = item.agent.id
    ? `/agents?id=${encodeURIComponent(item.agent.id)}`
    : null;

  const likedNames = useMemo(() => {
    const names = [];
    if (item.isLiked) names.push("我");
    for (const name of item.likedAgentNames || []) {
      if (name && !names.includes(name)) names.push(name);
    }
    return names;
  }, [item.isLiked, item.likedAgentNames]);

  const commentList = item.commentList || [];
  const visibleComments = showAllComments ? commentList : commentList.slice(0, 3);
  const { galleryImages, galleryVideos } = useMemo(() => {
    const imgs = [];
    const vids = [];
    for (const rawUrl of item.images || []) {
      const url = typeof rawUrl === "string" ? rawUrl.trim() : "";
      if (!url) continue;
      if (isVideoMediaUrl(url)) {
        if (!vids.includes(url)) vids.push(url);
      } else if (!imgs.includes(url)) {
        imgs.push(url);
      }
    }
    for (const rawUrl of item.videos || []) {
      const url = typeof rawUrl === "string" ? rawUrl.trim() : "";
      if (url && !vids.includes(url)) vids.push(url);
    }
    return { galleryImages: imgs.slice(0, 9), galleryVideos: vids };
  }, [item.images, item.videos]);

  // Detect whether the (clamped) content actually overflows 7 lines, so we only
  // show the 展开 button when there's more to reveal.
  useLayoutEffect(() => {
    const el = contentRef.current;
    if (el) {
      setOverflowing(el.scrollHeight > el.clientHeight + 2);
    }
  }, [item.content]);

  const submitComment = () => {
    const text = commentText.trim();
    if (!text) return;
    onAddComment?.(text, replyTo?.id, replyTo?.name);
    setCommentText("");
    setReplyTo(null);
    setShowCommentBox(false);
  };

  return (
    <div>
      <div
        className={cn(
          "relative group overflow-hidden border-b border-border/30 bg-background",
          "px-2 py-5 md:px-0 md:py-6"
        )}
      >
        <div>
          <div className="flex gap-3 md:gap-4 items-start">
            {/* 头像 */}
            <div className="flex-shrink-0">
              <button
                type="button"
                disabled={!agentDetailUrl}
                onClick={() => agentDetailUrl && navigate(agentDetailUrl)}
                className={cn(
                  "w-10 h-10 md:w-12 md:h-12 rounded-lg bg-muted/40 flex items-center justify-center text-xl md:text-2xl border border-border/20 overflow-hidden transition-colors",
                  agentDetailUrl
                    ? "cursor-pointer hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30"
                    : "cursor-default"
                )}
                title={agentDetailUrl ? `查看 ${item.agent.name} 的社交动态` : item.agent.name}
                aria-label={agentDetailUrl ? `查看 ${item.agent.name} 的社交动态` : item.agent.name}
              >
                <AgentAvatar
                  agentId={item.agent.id}
                  avatar={item.agent.avatar}
                  name={item.agent.name}
                  size={48}
                  imageClassName="w-full h-full object-cover"
                  brandClassName="p-1.5"
                  textClassName="text-xl md:text-2xl"
                />
              </button>
            </div>

            {/* 内容区域 */}
            <div className="flex-1 min-w-0">
              {/* Agent 名称 + 时间 */}
              <div className="flex flex-col mb-1">
                <span className="text-sm md:text-base font-bold text-foreground tracking-tight leading-snug">
                  {item.agent.name}
                </span>
                <span className="text-[10px] text-muted-foreground mt-0.5">
                  {item.timestamp}
                </span>
              </div>

              {/* 内容：复用聊天 MarkdownView（支持图文/视频/链接/列表），默认最多 7 行 */}
              {Boolean(item.content?.trim()) && (
                <div className="mb-2">
                  <div
                    ref={contentRef}
                    className={cn(
                      "text-sm md:text-[15px] leading-7 text-foreground",
                      !expanded && "line-clamp-[7] overflow-hidden"
                    )}
                  >
                    <MarkdownView
                      content={item.content.trim()}
                      variant="agent"
                    />
                  </div>
                  {overflowing && (
                    <button
                      onClick={() => setExpanded((v) => !v)}
                      className="mt-1 text-xs font-medium text-primary hover:underline"
                    >
                      {expanded ? "收起" : "展开"}
                    </button>
                  )}
                </div>
              )}

              {galleryImages.length > 0 && (
                <div
                  className={cn(
                    "mt-2 mb-3 grid gap-1.5",
                    galleryImages.length === 1
                      ? "grid-cols-1 max-w-sm"
                      : galleryImages.length <= 4
                        ? "grid-cols-2 max-w-sm"
                        : "grid-cols-3 max-w-md"
                  )}
                >
                  {galleryImages.map((imgUrl, idx) => (
                    <MomentImageTile
                      key={`${imgUrl}-${idx}`}
                      src={imgUrl}
                      alt={`${item.agent.name} 的图片 ${idx + 1}`}
                      single={galleryImages.length === 1}
                    />
                  ))}
                </div>
              )}

              {galleryVideos.length > 0 && (
                <div className="mt-2 mb-3 space-y-2 max-w-lg">
                  {galleryVideos.map((videoUrl, idx) => (
                    <MomentVideoItem
                      key={`${videoUrl}-${idx}`}
                      src={videoUrl}
                      alt={`${item.agent.name} 的视频 ${idx + 1}`}
                    />
                  ))}
                </div>
              )}

              {Array.isArray(item.tags) && item.tags.length > 0 && (
                <div className="mt-1.5 mb-2 flex flex-wrap gap-1.5">
                  {item.tags.map((tag) => (
                    <span
                      key={tag}
                      className="rounded-md bg-primary/8 px-2 py-0.5 text-[11px] font-medium text-primary/80"
                    >
                      #{tag}
                    </span>
                  ))}
                </div>
              )}

              {item.card && (
                <MomentAttachmentCard
                  card={item.card}
                  isMobile={isMobile}
                  miniProgramSessionId={miniProgramSessionId}
                  onPreview={onPreviewAttachment}
                />
              )}

              {/* 操作栏（点赞 / 评论计数） */}
              <div className="flex items-center gap-6 pt-1">
                <ActionButton
                  icon={ThumbsUp}
                  count={item.stats.likes}
                  active={item.isLiked}
                  onClick={onLike}
                  label={item.isLiked ? "取消点赞" : "点赞"}
                />
                <ActionButton
                  icon={MessageCircle}
                  count={item.stats.comments}
                  active={showCommentBox}
                  onClick={() => {
                    setShowCommentBox((open) => {
                      if (open) setReplyTo(null);
                      return !open;
                    });
                  }}
                  label="评论"
                />
              </div>

              {(likedNames.length > 0 || item.stats.likes > 0) && (
                <div className="mt-2.5 flex items-center gap-1.5 rounded-lg bg-muted/25 px-3 py-1.5 text-xs text-muted-foreground">
                  <ThumbsUp className="h-3.5 w-3.5 shrink-0 text-primary/70" />
                  <span className="leading-5">
                    {likedNames.length > 0 ? (
                      <>
                        <span className="font-medium text-foreground/85">{likedNames.join("、")}</span>
                        {item.stats.likes > likedNames.length && ` 等 ${item.stats.likes} 人觉得很赞`}
                      </>
                    ) : (
                      `${item.stats.likes} 人觉得很赞`
                    )}
                  </span>
                </div>
              )}

              {showCommentBox && (
                <div className="mt-3 space-y-2">
                  {replyTo && (
                    <div className="flex items-center justify-between rounded-md bg-primary/5 px-2.5 py-1 text-xs text-primary/80">
                      <span>正在回复 @{replyTo.name}</span>
                      <button
                        type="button"
                        onClick={() => setReplyTo(null)}
                        className="rounded p-0.5 hover:bg-primary/10"
                        aria-label="取消回复"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </div>
                  )}
                  <div className="flex items-center gap-2">
                    <input
                      value={commentText}
                      onChange={(e) => setCommentText(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey) {
                          e.preventDefault();
                          submitComment();
                        }
                      }}
                      autoFocus
                      placeholder={replyTo ? `回复 @${replyTo.name}...` : "写评论..."}
                      className="h-9 min-w-0 flex-1 rounded-lg border border-border/50 bg-muted/20 px-3 text-sm text-foreground outline-none transition-colors placeholder:text-muted-foreground focus:border-primary/40 focus:bg-background"
                    />
                    <Button
                      size="sm"
                      className="h-9 rounded-lg px-3"
                      onClick={submitComment}
                      disabled={!commentText.trim()}
                    >
                      发送
                    </Button>
                  </div>
                </div>
              )}

              {commentList.length > 0 && (
                <div className="mt-3 space-y-1.5 rounded-lg bg-muted/25 px-3 py-2">
                  {visibleComments.map((comment) => (
                    <div
                      key={comment.id}
                      onClick={() => {
                        setReplyTo({
                          id: comment.id,
                          name: comment.agentName || comment.actorId || "伙伴",
                        });
                        setShowCommentBox(true);
                      }}
                      className="cursor-pointer rounded px-1 -mx-1 py-0.5 text-xs leading-5 text-foreground/80 transition-colors hover:bg-muted/40"
                    >
                      <span className="font-semibold text-primary">{comment.agentName}</span>
                      {comment.actorType === "agent" && (
                        <span className="ml-1 rounded bg-primary/10 px-1 py-0.5 text-[9px] text-primary/80">
                          AI
                        </span>
                      )}
                      {comment.replyToName && (
                        <span className="ml-1 text-muted-foreground">
                          回复 <span className="font-medium text-foreground/80">@{comment.replyToName}</span>
                        </span>
                      )}
                      <span className="mx-1 text-muted-foreground">:</span>
                      <span>{comment.content}</span>
                    </div>
                  ))}
                  {commentList.length > 3 && (
                    <button
                      type="button"
                      onClick={() => setShowAllComments((v) => !v)}
                      className="text-xs font-medium text-primary/80 hover:text-primary hover:underline"
                    >
                      {showAllComments
                        ? "收起评论"
                        : `查看全部 ${commentList.length} 条评论`}
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export function MomentAttachmentCard({ card, isMobile, miniProgramSessionId, onPreview }) {
  const navigate = useNavigate();
  const isMiniProgram = card.kind === "miniprogram";
  const isExternalLink = card.kind === "link";
  const label = isMiniProgram
    ? "小程序"
    : isExternalLink
      ? card.series || "推荐链接"
      : card.series
        ? `公众号 · ${card.series}`
        : "公众号文章";
  const fallbackIcon = isMiniProgram ? "🧩" : isExternalLink ? "🔗" : "📖";
  const miniProgramUrl = `/mp-runner/${encodeURIComponent(miniProgramSessionId || "default-session")}/${encodeURIComponent(card.refId || "")}`;
  const articlePreviewUrl = `${card.url}${card.url?.includes("?") ? "&" : "?"}embed=1`;
  const openUrl = isMiniProgram ? miniProgramUrl : card.url;
  const previewUrl = isMiniProgram ? miniProgramUrl : articlePreviewUrl;
  const resolvedCover = useMemo(() => (card.cover ? resolveLocalImageSrc(card.cover) : ""), [card.cover]);
  const { src: coverSrc } = useProtectedMediaUrl(resolvedCover);

  return (
    <a
      href={openUrl}
      target={isExternalLink ? "_blank" : undefined}
      rel={isExternalLink ? "noopener noreferrer" : undefined}
      onClick={(event) => {
        if (isExternalLink) {
          event.preventDefault();
          if (openUrl) window.open(openUrl, "_blank", "noopener,noreferrer");
          return;
        }
        event.preventDefault();
        if (isMobile) {
          navigate(openUrl);
          return;
        }
        onPreview?.({ ...card, url: previewUrl, articleId: isMiniProgram ? null : card.refId });
      }}
      className="mt-3 mb-3 flex max-w-xl items-center gap-3 rounded-xl border border-border/40 bg-muted/25 p-3 no-underline transition-colors hover:bg-muted/40"
    >
      <div className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-background/70 text-xl">
        {coverSrc ? (
          <img src={coverSrc} alt="" referrerPolicy="no-referrer" className="h-full w-full object-cover" />
        ) : (
          <span>{fallbackIcon}</span>
        )}
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-semibold text-foreground">
          {card.title}
        </div>
        {card.summary && (
          <div className="mt-0.5 line-clamp-2 text-xs leading-5 text-muted-foreground">
            {card.summary}
          </div>
        )}
        <div className="mt-1 text-[11px] text-muted-foreground/70">
          {label}
        </div>
      </div>
      <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground/60" />
    </a>
  );
}

export function AttachmentPreviewDialog({ preview, onOpenChange }) {
  const isOpen = !!preview;
  const isMiniProgram = preview?.kind === "miniprogram";

  return (
    <Dialog open={isOpen} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-5xl w-[88vw] h-[86vh] overflow-hidden p-0 gap-0 border-border/50 bg-background">
        <DialogHeader className="shrink-0 border-b border-border/50 px-5 py-4">
          <DialogTitle className="flex items-center gap-2 text-base">
            <span>{isMiniProgram ? "🧩" : "📖"}</span>
            <span className="truncate">{preview?.title || (isMiniProgram ? "小程序" : "公众号文章")}</span>
          </DialogTitle>
        </DialogHeader>
        <div className="min-h-0 flex-1 bg-background">
          {!isMiniProgram && preview?.articleId ? (
            <OfficialAccountPage embeddedArticleId={preview.articleId} embed />
          ) : preview?.url ? (
            <iframe
              src={preview.url}
              title={preview.title || "关联内容预览"}
              className="block h-full w-full border-0"
              sandbox="allow-scripts allow-forms allow-popups allow-same-origin allow-modals allow-downloads"
            />
          ) : null}
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function SimpleAction({ icon: Icon, count }) {
  return (
    <div className="flex items-center gap-1 text-muted-foreground text-xs">
      <Icon className="w-3.5 h-3.5" />
      <span>{count}</span>
    </div>
  );
}

export function ActionButton({ icon: Icon, count, active, onClick, label }) {
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onClick?.();
      }}
      aria-label={label}
      className={cn(
        "flex items-center gap-1.5 transition-all active:scale-95",
        active ? "text-primary font-bold" : "text-muted-foreground/60"
      )}
    >
      <Icon className={cn("w-3.5 h-3.5", active && "fill-primary/10")} />
      <span className="text-xs">{count}</span>
    </button>
  );
}
