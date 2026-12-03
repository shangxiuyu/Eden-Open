import { useEffect, useMemo, useRef, useState } from "react";
import { Check, Pencil, Search, Star, X } from "lucide-react";
import type { FavoriteItem, FavoriteRef } from "@shared/types";
import { cn } from "~/lib/utils";
import { MarkdownView } from "./MarkdownView";
import {
  collectFavoriteItemImages,
  collectFavoriteImages,
} from "~/utils/favoriteImageUtils";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import {
  MODAL_LAYER_CLASS,
  NESTED_MODAL_LAYER_CLASS,
  ModalPortal,
} from "@/components/ui/ModalPortal";
import { AgentAvatar } from "@/components/common/AgentAvatar";

interface FavoriteApiItem {
  id: string;
  title: string;
  items: FavoriteRef["items"];
  createdAt?: number;
}

interface FavoritePickerProps {
  /** Called with the chosen favorite, or invoked via onClose with no arg to cancel. */
  onSelect: (fav: FavoriteRef) => void;
  onClose: () => void;
}

/**
 * Modal that lists all Eden favorites (WeChat-style chat-record snapshots) and
 * lets the user search + pick one to attach to the current chat. Search matches
 * both the favorite title and the text of any message inside it.
 */
export function FavoritePicker({ onSelect, onClose }: FavoritePickerProps) {
  const [favorites, setFavorites] = useState<FavoriteApiItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch("/api/favorites");
        const data = await res.json();
        if (!cancelled) setFavorites(Array.isArray(data) ? data : []);
      } catch (e) {
        console.error("[FavoritePicker] failed to load favorites", e);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    inputRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const filtered = useMemo(() => {
    const q = query.trim();
    if (!q) return favorites;
    return favorites.filter((f) => {
      if (fuzzyMatchFields([f.title], q)) return true;
      return (f.items || []).some((it) => fuzzyMatchFields([it.content], q));
    });
  }, [favorites, query]);

  return (
    <ModalPortal>
      <div
        className={`fixed inset-0 ${MODAL_LAYER_CLASS} flex items-center justify-center bg-black/40 backdrop-blur-sm animate-in fade-in duration-150`}
        onClick={onClose}
      >
      <div
        className="w-[92vw] max-w-lg max-h-[80vh] flex flex-col rounded-2xl bg-popover border border-premium-border shadow-2xl animate-in zoom-in-95 slide-in-from-bottom-2 duration-200"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-4 pt-4 pb-2">
          <div className="flex items-center gap-2">
            <Star className="w-4 h-4 text-yellow-500" fill="currentColor" />
            <span className="font-semibold text-sm">选择收藏发送到聊天</span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="w-7 h-7 rounded-lg flex items-center justify-center text-premium-text-tertiary hover:text-premium-text-primary hover:bg-premium-bg-hover transition-colors"
          >
            <X size={16} />
          </button>
        </div>

        {/* Search */}
        <div className="px-4 pb-3">
          <div className="flex items-center gap-2 px-3 h-9 rounded-lg bg-premium-bg-main border border-premium-border/60 focus-within:border-premium-primary/70 transition-colors">
            <Search size={15} className="text-premium-text-tertiary flex-shrink-0" />
            <input
              ref={inputRef}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索收藏（标题或内容）…"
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

        {/* List */}
        <div className="flex-1 overflow-y-auto px-2 pb-3 nice-scrollbar">
          {loading ? (
            <div className="py-16 text-center text-sm text-muted-foreground">加载中…</div>
          ) : filtered.length === 0 ? (
            <div className="py-16 text-center text-sm text-muted-foreground">
              {favorites.length === 0 ? "还没有收藏" : "没有匹配的收藏"}
            </div>
          ) : (
            <div className="space-y-1.5">
              {filtered.map((fav) => {
                const preview = (fav.items || []).slice(0, 2);
                return (
                  <button
                    key={fav.id}
                    type="button"
                    onClick={() =>
                      onSelect({ id: fav.id, title: fav.title, items: fav.items || [] })
                    }
                    className="w-full text-left px-3 py-2.5 rounded-xl border border-transparent hover:border-premium-border/60 hover:bg-premium-bg-hover transition-colors"
                  >
                    <div className="flex items-center gap-2 mb-1">
                      <Star className="w-3.5 h-3.5 text-yellow-500 flex-shrink-0" fill="currentColor" />
                      <span className="font-medium text-[13px] truncate">{fav.title}</span>
                      <span className="ml-auto text-[10px] text-muted-foreground flex-shrink-0">
                        {(fav.items || []).length} 条
                      </span>
                    </div>
                    {preview.map((it, idx) => (
                      <div
                        key={idx}
                        className="text-[12px] text-muted-foreground truncate pl-6"
                      >
                        <span className="text-premium-text-secondary/80">
                          {it.senderName || (it.isUser ? "我" : "Agent")}：
                        </span>
                        {it.content}
                      </div>
                    ))}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>
      </div>
    </ModalPortal>
  );
}

/**
 * Compact favorite card shown inside a chat bubble (sent / persisted message)
 * and as the pending pill above the input before sending.
 */
export function FavoriteCard({
  favorite,
  onRemove,
  variant = "bubble",
}: {
  favorite: FavoriteRef;
  onRemove?: () => void;
  variant?: "bubble" | "pending";
}) {
  const [localFavorite, setLocalFavorite] = useState(favorite);
  useEffect(() => setLocalFavorite(favorite), [favorite]);
  const items = localFavorite.items || [];
  const preview = items.slice(0, 3);
  const previewImages = collectFavoriteImages(localFavorite);
  // Bubble (sent/persisted) cards are clickable to view full detail; the
  // pending pill above the input is not (it has a remove button instead).
  const clickable = variant === "bubble";
  const [showDetail, setShowDetail] = useState(false);

  return (
    <>
      <div
        onClick={clickable ? () => setShowDetail(true) : undefined}
        className={cn(
          "rounded-xl border bg-card/70 overflow-hidden",
          variant === "pending"
            ? "border-premium-border/70 w-full max-w-sm"
            : "border-border/50 w-[260px] sm:w-[300px] shadow-sm cursor-pointer hover:border-border hover:bg-card transition-colors"
        )}
      >
        <div className="flex items-center gap-2 px-3 py-2 bg-muted/40 border-b border-border/40">
          <Star className="w-3.5 h-3.5 text-yellow-500 flex-shrink-0" fill="currentColor" />
          <span className="font-semibold text-[12.5px] truncate text-foreground">
            {localFavorite.title}
          </span>
          <span className="ml-auto text-[10px] text-muted-foreground flex-shrink-0">
            {items.length} 条
          </span>
          {onRemove && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onRemove();
              }}
              className="text-premium-text-tertiary hover:text-red-500 transition-colors flex-shrink-0"
              title="移除"
            >
              <X size={13} />
            </button>
          )}
        </div>
        <div className="px-3 py-2 space-y-1">
          {preview.map((it, idx) => (
            <div key={idx} className="text-[12px] leading-snug">
              <span className="font-medium text-muted-foreground">
                {it.senderName || (it.isUser ? "我" : "Agent")}：
              </span>
              <span className="text-foreground/80 break-words line-clamp-2">{it.content}</span>
            </div>
          ))}
          {previewImages.length > 0 && (
            <div className="grid grid-cols-3 gap-1.5 pt-1">
              {previewImages.map((src, idx) => (
                <img
                  key={`${src.slice(0, 24)}-${idx}`}
                  src={src}
                  alt=""
                  className="aspect-square w-full rounded-lg border border-border/40 object-cover"
                  loading="lazy"
                />
              ))}
            </div>
          )}
          {items.length > preview.length && (
            <div className="text-[11px] text-primary/70">共 {items.length} 条消息</div>
          )}
        </div>
      </div>

      {showDetail && (
        <FavoriteDetailModal favorite={localFavorite} onClose={() => setShowDetail(false)} onUpdate={setLocalFavorite} />
      )}
    </>
  );
}

/** Full-content modal for a favorite (all messages, markdown-rendered). */
function FavoriteDetailModal({
  favorite,
  onClose,
  onUpdate,
}: {
  favorite: FavoriteRef;
  onClose: () => void;
  onUpdate: (favorite: FavoriteRef) => void;
}) {
  const [isEditing, setIsEditing] = useState(false);
  const [titleDraft, setTitleDraft] = useState(favorite.title);
  const [itemsDraft, setItemsDraft] = useState<FavoriteItem[]>(favorite.items || []);
  const [isSaving, setIsSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [previewImage, setPreviewImage] = useState<string | null>(null);
  const items = isEditing ? itemsDraft : favorite.items || [];

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (previewImage) {
        setPreviewImage(null);
      } else {
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, previewImage]);

  const startEditing = () => {
    setTitleDraft(favorite.title);
    setItemsDraft((favorite.items || []).map((item) => ({ ...item })));
    setSaveError("");
    setIsEditing(true);
  };

  const cancelEditing = () => {
    setTitleDraft(favorite.title);
    setItemsDraft((favorite.items || []).map((item) => ({ ...item })));
    setSaveError("");
    setIsEditing(false);
  };

  const updateItemContent = (index: number, content: string) => {
    setItemsDraft((currentItems) =>
      currentItems.map((item, itemIndex) =>
        itemIndex === index ? { ...item, content } : item
      )
    );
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
      if (!response.ok) {
        throw new Error(`Failed to update favorite: ${response.status}`);
      }
      onUpdate({ ...favorite, title, items: itemsDraft });
      setIsEditing(false);
    } catch (error) {
      console.error("[FavoriteDetailModal] failed to update favorite", error);
      setSaveError("保存失败，请稍后重试");
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <ModalPortal>
      <div
        className={`fixed inset-0 ${NESTED_MODAL_LAYER_CLASS} flex items-center justify-center bg-black/40 backdrop-blur-sm animate-in fade-in duration-150`}
        onClick={onClose}
      >
      <div
        className="w-[92vw] max-w-2xl max-h-[82vh] flex flex-col rounded-2xl bg-popover border border-premium-border shadow-2xl animate-in zoom-in-95 slide-in-from-bottom-2 duration-200"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-5 pt-4 pb-3 border-b border-border/40">
          <div className="flex items-center gap-2 min-w-0">
            <Star className="w-4 h-4 text-yellow-500 flex-shrink-0" fill="currentColor" />
            {isEditing ? (
              <input
                value={titleDraft}
                onChange={(event) => setTitleDraft(event.target.value)}
                aria-label="收藏标题"
                className="min-w-0 flex-1 bg-transparent border-b border-premium-border/70 px-0 py-0.5 text-sm font-semibold text-foreground outline-none focus:border-premium-primary"
              />
            ) : (
              <span className="font-semibold text-sm truncate">{favorite.title}</span>
            )}
            <span className="text-[11px] text-muted-foreground flex-shrink-0">
              {items.length} 条
            </span>
          </div>
          <div className="flex items-center gap-1">
            {isEditing ? (
              <>
                <button
                  type="button"
                  onClick={saveEditing}
                  disabled={isSaving}
                  aria-label="保存收藏"
                  title="保存"
                  className="w-7 h-7 rounded-lg flex items-center justify-center text-premium-text-tertiary hover:text-premium-primary hover:bg-premium-bg-hover disabled:cursor-not-allowed disabled:opacity-50 transition-colors"
                >
                  <Check size={16} />
                </button>
                <button
                  type="button"
                  onClick={cancelEditing}
                  disabled={isSaving}
                  aria-label="取消编辑"
                  title="取消编辑"
                  className="w-7 h-7 rounded-lg flex items-center justify-center text-premium-text-tertiary hover:text-premium-text-primary hover:bg-premium-bg-hover disabled:cursor-not-allowed disabled:opacity-50 transition-colors"
                >
                  <X size={16} />
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={startEditing}
                aria-label="编辑收藏"
                title="编辑"
                className="w-7 h-7 rounded-lg flex items-center justify-center text-premium-text-tertiary hover:text-premium-primary hover:bg-premium-bg-hover transition-colors"
              >
                <Pencil size={15} />
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              disabled={isSaving}
              aria-label="关闭"
              title="关闭"
              className="w-7 h-7 rounded-lg flex items-center justify-center text-premium-text-tertiary hover:text-premium-text-primary hover:bg-premium-bg-hover disabled:cursor-not-allowed disabled:opacity-50 transition-colors"
            >
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4 space-y-4 nice-scrollbar">
          {items.map((it, idx) => {
            const itemImages = collectFavoriteItemImages(it);
            return (
              <div key={idx} className="flex items-start gap-2.5">
                <FavoriteItemAvatar avatar={it.avatar} name={it.senderName} />
                <div className="min-w-0 flex-1">
                  <div className="text-[11px] font-semibold text-muted-foreground mb-1">
                    {it.senderName || (it.isUser ? "我" : "Agent")}
                  </div>
                  {isEditing ? (
                    <textarea
                      value={it.content || ""}
                      onChange={(event) => updateItemContent(idx, event.target.value)}
                      aria-label={`收藏内容 ${idx + 1}`}
                      rows={3}
                      className="w-full resize-y rounded-lg border border-premium-border/70 bg-premium-bg-main px-3 py-2 text-[13px] leading-relaxed text-foreground outline-none focus:border-premium-primary"
                    />
                  ) : (
                    <div className="text-[13px] leading-relaxed text-foreground/90 break-words overflow-hidden">
                      <MarkdownView content={it.content || ""} variant="agent" />
                    </div>
                  )}
                  {itemImages.length > 0 && (
                    <div className="mt-2 grid grid-cols-3 gap-2">
                      {itemImages.map((src, imageIdx) => (
                        <button
                          key={`${src.slice(0, 24)}-${imageIdx}`}
                          type="button"
                          onClick={() => setPreviewImage(src)}
                          aria-label={`放大查看收藏图片 ${imageIdx + 1}`}
                          className="group aspect-square w-full overflow-hidden rounded-xl border border-border/40 bg-muted/20 text-left transition-colors hover:border-primary/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                        >
                          <img
                            src={src}
                            alt={`收藏图片 ${imageIdx + 1}`}
                            loading="lazy"
                            className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.03]"
                          />
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
          {saveError && (
            <div className="text-[12px] text-red-500" role="alert">
              {saveError}
            </div>
          )}
        </div>
      </div>
      </div>
      {previewImage && (
        <div
          className="fixed inset-0 z-[220] flex items-center justify-center bg-black/80 p-6 backdrop-blur-sm animate-in fade-in duration-150"
          role="dialog"
          aria-modal="true"
          aria-label="图片预览"
          onClick={() => setPreviewImage(null)}
        >
          <button
            type="button"
            onClick={() => setPreviewImage(null)}
            aria-label="关闭图片预览"
            title="关闭"
            className="absolute right-5 top-5 z-10 flex h-9 w-9 items-center justify-center rounded-full bg-black/45 text-white/80 transition-colors hover:bg-black/70 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/80"
          >
            <X size={20} />
          </button>
          <img
            src={previewImage}
            alt="收藏图片预览"
            onClick={(event) => event.stopPropagation()}
            className="max-h-[calc(100vh-3rem)] max-w-[calc(100vw-3rem)] rounded-lg object-contain shadow-2xl"
          />
        </div>
      )}
    </ModalPortal>
  );
}

/** 收藏消息的 Agent 头像统一走品牌 SVG，未知来源才回退到原头像。 */
function FavoriteItemAvatar({ avatar, name }: { avatar?: string; name?: string }) {
  return (
    <div className="w-8 h-8 rounded-lg overflow-hidden bg-muted/40 border border-border/40 flex items-center justify-center flex-shrink-0">
      <AgentAvatar
        avatar={avatar}
        name={name}
        size={32}
        imageClassName="w-full h-full object-cover"
        brandClassName="p-1"
        textClassName="text-sm"
      />
    </div>
  );
}
