import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { useEdenStore } from "../../store/useEdenStore";
import { wsClient } from "../../utils/WebSocketClient";
import { MarkdownView } from "../common/MarkdownView";
import {
  Check,
  Clock,
  Newspaper,
  Plus,
  RefreshCw,
  Rss,
  Sparkles,
  X,
} from "lucide-react";
import { useSearchParams } from "react-router-dom";
import { MobileBackButton } from "@/components/common/MobileBackButton";
import { AgentAvatar } from "@/components/common/AgentAvatar";

// If the body opens with an H1/H2 that's identical to the title, drop it — the
// title is already shown prominently above, so a duplicate heading is just noise.
function stripDuplicateTitleHeading(content: string, title?: string): string {
  if (!content || !title) return content || "";
  const lines = content.split("\n");
  let i = 0;
  while (i < lines.length && lines[i].trim() === "") i++;
  const m = lines[i]?.match(/^#{1,2}\s+(.+?)\s*$/);
  if (m && m[1].trim() === title.trim()) {
    return lines.slice(i + 1).join("\n").replace(/^\s+/, "");
  }
  return content;
}

// 官方公众号专属科技矢量头像（彻底杜绝 emoji）
function OfficialDigestAvatar({ size = 36 }: { size?: number }) {
  return (
    <div
      className="rounded-xl flex items-center justify-center relative overflow-hidden shadow-sm flex-shrink-0"
      style={{
        width: size,
        height: size,
        background: "linear-gradient(135deg, #4F46E5 0%, #3B82F6 50%, #06B6D4 100%)",
      }}
    >
      <div className="absolute inset-0 bg-white/10 backdrop-blur-[0.5px]" />
      <Sparkles
        className="text-white drop-shadow-sm relative z-10"
        size={Math.round(size * 0.52)}
      />
    </div>
  );
}

function Avatar({
  agentId,
  agentName,
  src,
  size = 24,
}: {
  agentId?: string;
  agentName?: string;
  src?: string;
  size?: number;
}) {
  if (agentId === AI_DIGEST_AGENT_ID) {
    return <OfficialDigestAvatar size={size} />;
  }
  return (
    <div
      className="rounded-full bg-primary/10 flex items-center justify-center overflow-hidden flex-shrink-0"
      style={{ width: size, height: size, fontSize: Math.round(size * 0.6) }}
    >
      <AgentAvatar
        agentId={agentId}
        avatar={src}
        name={agentName}
        size={size}
        imageClassName="w-full h-full object-cover"
        brandClassName="p-[12%]"
        textClassName="text-inherit"
      />
    </div>
  );
}

const DEFAULT_ACCOUNT_ID = "__default__";
const DEFAULT_ACCOUNT_NAME = "综合";
const DEFAULT_ACCOUNT_ICON = "📰";

export const AI_DIGEST_AGENT_ID = "ai-digest-agent@eden.ai";

const effAccountId = (a: any): string =>
  a?.accountId || a?.metadata?.accountId || DEFAULT_ACCOUNT_ID;

interface DisplayAccount {
  id: string;
  agentId: string;
  agentName: string;
  name: string;
  avatar?: string;
  description?: string;
  isDefault: boolean;
  count: number;
}

interface OfficialAccountPageProps {
  embeddedArticleId?: string | null;
  embed?: boolean;
  hideListHeader?: boolean;
  onArticleOpenChange?: (open: boolean) => void;
}

export function OfficialAccountPage({
  embeddedArticleId = null,
  embed = false,
  hideListHeader = false,
  onArticleOpenChange,
}: OfficialAccountPageProps = {}) {
  const articles = useEdenStore((state) => state.articles);
  const accounts = useEdenStore((state) => state.accounts);
  const agents = useEdenStore((state) => state.agents);
  const subscriptions = useEdenStore((state) => state.subscriptions);
  const [searchParams, setSearchParams] = useSearchParams();
  const [selectedArticle, setSelectedArticle] = useState<any | null>(null);
  const [selectedAccountId, setSelectedAccountId] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [isRefreshingDaily, setIsRefreshingDaily] = useState(false);

  const articleId = embeddedArticleId || searchParams.get("articleId");
  const isEmbed = embed || searchParams.get("embed") === "1";

  // 默认是否订阅了官方 AI 日报（默认不订阅，由用户主动选择）
  const isDigestSubscribed = subscriptions.includes(AI_DIGEST_AGENT_ID);

  const handleSubscribeDigest = () => {
    wsClient.subscribeToAgent(AI_DIGEST_AGENT_ID);
    // 订阅后立马拉取并推送当天的日报数据，并刷新文章列表
    wsClient.generateAiDaily(false);
    wsClient.getArticles(50);
  };

  const handleUnsubscribeDigest = () => {
    wsClient.unsubscribeFromAgent(AI_DIGEST_AGENT_ID);
    wsClient.getSubscriptions();
    wsClient.getArticles(50);
  };

  const handleToggleDigestSubscription = () => {
    if (isDigestSubscribed) {
      handleUnsubscribeDigest();
    } else {
      handleSubscribeDigest();
    }
  };

  useEffect(() => {
    wsClient.getArticles(50);
    wsClient.getSubscriptions();
    // 页面进入时静默按需补全（若今日未生成则后台静默拉取，无需用户手动刷新）
    wsClient.generateAiDaily(false);
    const unsub = wsClient.subscribeConnection((connected) => {
      if (connected) {
        wsClient.getArticles(50);
        wsClient.getSubscriptions();
        wsClient.generateAiDaily(false);
      }
    });
    return () => unsub?.();
  }, []);

  useEffect(() => {
    onArticleOpenChange?.(!!selectedArticle);
  }, [onArticleOpenChange, selectedArticle]);

  useEffect(() => {
    if (!articleId) {
      setSelectedArticle(null);
      return;
    }
    if (articles.length === 0) return;
    const matched = articles.find((a) => a.id === articleId);
    if (matched) {
      setSelectedArticle(matched);
      setSelectedAccountId(null);
    } else {
      setSelectedArticle(null);
    }
  }, [articleId, articles]);

  const displayAccounts: DisplayAccount[] = useMemo(() => {
    const agentName = (id: string) =>
      agents.find((ag) => ag.id === id)?.name ||
      articles.find((a) => a.agentId === id)?.metadata?.agentName ||
      id;

    const map = new Map<string, DisplayAccount>();
    for (const acc of accounts) {
      map.set(acc.id, {
        id: acc.id,
        agentId: acc.agentId,
        agentName: agentName(acc.agentId),
        name: acc.name,
        avatar: acc.avatar || undefined,
        description: acc.description || undefined,
        isDefault: false,
        count: 0,
      });
    }
    for (const a of articles) {
      const id = effAccountId(a);
      const meta = a.metadata || {};
      if (!map.has(id)) {
        const isDefault = id === DEFAULT_ACCOUNT_ID;
        map.set(id, {
          id,
          agentId: isDefault ? "" : a.agentId,
          agentName: isDefault ? "" : agentName(a.agentId),
          name: isDefault ? DEFAULT_ACCOUNT_NAME : meta.accountName || id,
          avatar: isDefault ? DEFAULT_ACCOUNT_ICON : meta.accountAvatar || meta.avatar || undefined,
          isDefault,
          count: 0,
        });
      }
      const rec = map.get(id)!;
      rec.count += 1;
      if (!rec.isDefault && !rec.avatar) rec.avatar = meta.accountAvatar || meta.avatar || undefined;
    }
    return Array.from(map.values()).sort(
      (x, y) => y.count - x.count || x.agentName.localeCompare(y.agentName),
    );
  }, [articles, accounts, agents]);

  // 用户要求删除待确认和已发布的切换，直接展示正式文章列表
  const publishedArticles = useMemo(() => {
    let list = articles.filter(
      (a) => !a.metadata?.status || a.metadata?.status === "published"
    );
    if (selectedAccountId) {
      list = list.filter((a) => effAccountId(a) === selectedAccountId || a.agentId === selectedAccountId);
    }
    return list;
  }, [articles, selectedAccountId]);

  const accountOf = (a: any) => displayAccounts.find((acc) => acc.id === effAccountId(a));

  const formatDate = (ts: number) => {
    if (!ts) return "";
    const date = new Date(ts);
    return date.toLocaleDateString("zh-CN", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  };

  const handleRefreshDaily = () => {
    setIsRefreshingDaily(true);
    wsClient.generateAiDaily(true);
    setTimeout(() => setIsRefreshingDaily(false), 2000);
  };

  // ── 文章详情 ─────────────────────────────────────────────────────────────
  if (selectedArticle) {
    const acc = accountOf(selectedArticle);
    return (
      <div className="flex flex-col h-full bg-background relative z-10 w-full overflow-hidden">
        {!isEmbed && (
          <div className="h-14 border-b border-border/60 flex items-center px-4 bg-background sticky top-0 z-20 flex-shrink-0">
            <MobileBackButton
              onClick={() => {
                setSelectedArticle(null);
                if (!embeddedArticleId && articleId) {
                  const next = new URLSearchParams(searchParams);
                  next.delete("articleId");
                  setSearchParams(next, { replace: true });
                }
              }}
              className="text-muted-foreground hover:text-foreground"
            />
            <div className="flex-1 text-center font-medium text-[15px] text-foreground truncate px-4">
              {acc?.name || DEFAULT_ACCOUNT_NAME}
            </div>
            <div className="w-9"></div>
          </div>
        )}

        <div className="chat-message-scrollbar flex-1 overflow-y-auto bg-background">
          <div
            className={`max-w-3xl mx-auto px-6 sm:px-12 min-h-full ${isEmbed ? "py-8 bg-background" : "py-9 bg-background"
              }`}
          >
            <h1 className="text-2xl sm:text-3xl font-semibold text-foreground mb-5 leading-snug">
              {selectedArticle.title}
            </h1>

            <div className="flex items-center flex-wrap gap-x-3 gap-y-2 mb-8 text-xs text-muted-foreground border-b border-border/60 pb-5">
              <div className="flex items-center gap-1.5">
                <Avatar
                  agentId={acc?.agentId || selectedArticle.agentId}
                  agentName={
                    acc?.agentName ||
                    selectedArticle.metadata?.agentName ||
                    selectedArticle.agentId
                  }
                  src={acc?.avatar || selectedArticle.metadata?.avatar}
                  size={22}
                />
                <span className="font-medium text-foreground/80">
                  {acc?.name || DEFAULT_ACCOUNT_NAME}
                </span>
              </div>
              {selectedArticle.metadata?.agentName && (
                <span className="text-muted-foreground/70">
                  {selectedArticle.metadata.agentName}
                </span>
              )}
              <div className="flex items-center">
                <Clock size={13} className="mr-1.5" />
                <span>{formatDate(selectedArticle.publishedAt)}</span>
              </div>
            </div>

            {selectedArticle.coverImage && (
              <div className="mb-9 rounded-lg overflow-hidden bg-muted/20">
                <img
                  src={selectedArticle.coverImage}
                  alt="Cover"
                  className="w-full h-auto object-cover max-h-[400px]"
                />
              </div>
            )}

            <MarkdownView
              variant="article"
              content={stripDuplicateTitleHeading(
                selectedArticle.content,
                selectedArticle.title
              )}
            />
          </div>
        </div>
      </div>
    );
  }

  // ── 列表 ─────────────────────────────────────────────────────────────────
  return (
    <div className="flex flex-col h-full bg-transparent w-full text-foreground">
      {!hideListHeader && (
        <div className="h-14 border-b border-border/60 flex items-center justify-between px-5 sm:px-6 bg-background flex-shrink-0">
          <div className="flex items-center gap-4">
            <div className="flex min-w-0 items-baseline gap-2">
              <h1 className="text-base font-semibold text-foreground">公众号</h1>
              <span className="text-[11px] tabular-nums text-muted-foreground hidden sm:inline">
                {publishedArticles.length} 篇
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            {/* 刷新最新日报按钮 */}
            <button
              onClick={handleRefreshDaily}
              disabled={isRefreshingDaily}
              className="flex h-8 items-center gap-1.5 rounded-md px-2.5 text-xs font-medium text-emerald-600 dark:text-emerald-400 bg-emerald-500/10 hover:bg-emerald-500/20 transition-colors border border-emerald-500/20 disabled:opacity-50"
              title="实时拉取今日最新 AI 精选日报"
            >
              <RefreshCw size={13} className={isRefreshingDaily ? "animate-spin" : ""} />
              <span className="hidden sm:inline">
                {isRefreshingDaily ? "正在刷新..." : "刷新最新日报"}
              </span>
            </button>

            {/* 订阅按钮：点击在右侧滑出抽屉 */}
            <button
              onClick={() => setDrawerOpen(true)}
              className="flex h-8 items-center gap-1.5 rounded-md px-3 text-xs font-medium bg-primary text-primary-foreground hover:bg-primary/90 transition-colors shadow-sm"
              title="管理订阅公众号"
            >
              <Rss size={14} />
              <span>订阅</span>
              {isDigestSubscribed && (
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-300 ml-0.5 animate-pulse" />
              )}
            </button>
          </div>
        </div>
      )}

      <div className="chat-message-scrollbar flex-1 overflow-y-auto px-4 py-5 sm:px-6">
        <div className="w-full max-w-5xl flex flex-col space-y-5">
          {/* 顶部：已订阅的公众号小卡片流（严格对齐红框与绿色区域尺寸） */}
          <div className="flex flex-col">
            {/* 横向卡片流：对应尺寸 (宽~245px, 高~120px) */}
            <div className="flex items-stretch gap-3.5 overflow-x-auto pb-1.5 pt-0.5 no-scrollbar">
              {/* 官方 AI 前沿智阅卡片 */}
              <div
                onClick={() =>
                  setSelectedAccountId(
                    selectedAccountId === AI_DIGEST_AGENT_ID ? null : AI_DIGEST_AGENT_ID
                  )
                }
                className={`group relative w-[245px] h-[122px] shrink-0 p-3.5 rounded-xl border flex flex-col justify-between transition-all cursor-pointer ${selectedAccountId === AI_DIGEST_AGENT_ID
                    ? "bg-primary/[0.06] border-primary shadow-sm"
                    : isDigestSubscribed
                      ? "bg-card/70 hover:bg-card border-border/70 hover:border-border/90 hover:shadow-sm"
                      : "bg-muted/20 hover:bg-muted/30 border-dashed border-border/80"
                  }`}
              >
                {/* 顶部：头像 + 标题 + 徽标/订阅操作 */}
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <OfficialDigestAvatar size={34} />
                    <div className="min-w-0">
                      <div className="flex items-center gap-1">
                        <span className="text-[13px] font-semibold text-foreground truncate">
                          AI 前沿智阅
                        </span>
                        <span className="px-1 py-0.2 rounded text-[8.5px] font-medium bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 shrink-0">
                          官方
                        </span>
                      </div>
                      <span className="text-[10px] text-muted-foreground/75 truncate block">
                        每日 09:00 更新
                      </span>
                    </div>
                  </div>

                  {/* 状态标 / 快捷订阅与取消订阅操作 */}
                  {isDigestSubscribed ? (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleUnsubscribeDigest();
                      }}
                      className="group/btn flex items-center gap-1 px-2.5 py-1 text-[10px] font-medium rounded-md bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30 hover:bg-rose-500/10 hover:text-rose-600 hover:border-rose-500/30 transition-all shrink-0 cursor-pointer"
                      title="点击取消订阅"
                    >
                      <Check size={11} className="group-hover/btn:hidden" />
                      <X size={11} className="hidden group-hover/btn:inline text-rose-500" />
                      <span className="group-hover/btn:hidden">已订阅</span>
                      <span className="hidden group-hover/btn:inline">取消订阅</span>
                    </button>
                  ) : (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleSubscribeDigest();
                      }}
                      className="px-2.5 py-1 text-[10px] font-medium bg-primary text-primary-foreground rounded-md hover:bg-primary/90 transition-colors shadow-xs shrink-0 flex items-center gap-1 cursor-pointer"
                    >
                      <Plus size={11} />
                      <span>订阅</span>
                    </button>
                  )}
                </div>

                {/* 简介内容 */}
                <p className="text-[11px] text-muted-foreground line-clamp-2 leading-relaxed mt-1.5">
                  全网最新 AI 科技趋势、热门开源项目与大模型深度突破，每日早间智能送达。
                </p>

                {/* 底部微信息 */}
                <div className="flex items-center justify-between text-[10px] text-muted-foreground/60 pt-1 border-t border-border/30">
                  <span>
                    {isDigestSubscribed ? "每日早间推送" : "点击卡片查看"}
                  </span>
                  {selectedAccountId === AI_DIGEST_AGENT_ID && (
                    <span className="text-primary font-medium">筛选中</span>
                  )}
                </div>
              </div>

              {/* 其他用户已订阅的专栏/主题小卡片 */}
              {displayAccounts
                .filter((acc) => !acc.isDefault && subscriptions.includes(acc.id))
                .map((acc) => (
                  <div
                    key={acc.id}
                    onClick={() =>
                      setSelectedAccountId(
                        selectedAccountId === acc.id ? null : acc.id
                      )
                    }
                    className={`group relative w-[245px] h-[122px] shrink-0 p-3.5 rounded-xl border flex flex-col justify-between transition-all cursor-pointer ${selectedAccountId === acc.id
                        ? "bg-primary/[0.06] border-primary shadow-sm"
                        : "bg-card/70 hover:bg-card border-border/70 hover:border-border/90 hover:shadow-sm"
                      }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <Avatar
                          agentId={acc.agentId}
                          agentName={acc.agentName}
                          src={acc.avatar}
                          size={32}
                        />
                        <div className="min-w-0">
                          <span className="text-[13px] font-semibold text-foreground truncate block">
                            {acc.name}
                          </span>
                          <span className="text-[10px] text-muted-foreground/75 truncate block">
                            by {acc.agentName}
                          </span>
                        </div>
                      </div>
                      <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 shrink-0 mt-1 border-2 border-background shadow-xs" />
                    </div>

                    <p className="text-[11px] text-muted-foreground line-clamp-2 leading-relaxed mt-1.5">
                      {acc.description || `由 ${acc.agentName} 负责撰写的专栏内容。`}
                    </p>

                    <div className="flex items-center justify-between text-[10px] text-muted-foreground/60 pt-1 border-t border-border/30">
                      <span>{acc.count} 篇收录</span>
                      {selectedAccountId === acc.id && (
                        <span className="text-primary font-medium">筛选中</span>
                      )}
                    </div>
                  </div>
                ))}

              {/* 右侧：添加订阅 / 发现更多公众号虚线卡片 */}
              <div
                onClick={() => setDrawerOpen(true)}
                className="w-[140px] sm:w-[160px] h-[122px] shrink-0 p-3.5 rounded-xl border border-dashed border-border/80 bg-muted/10 hover:bg-muted/25 transition-all cursor-pointer flex flex-col items-center justify-center text-center gap-2 group"
              >
                <div className="w-8 h-8 rounded-full bg-muted flex items-center justify-center text-muted-foreground group-hover:text-primary group-hover:bg-primary/10 transition-colors">
                  <Plus size={16} />
                </div>
                <div>
                  <span className="text-xs font-medium text-foreground block">
                    订阅更多
                  </span>
                  <span className="text-[10px] text-muted-foreground block mt-0.5">
                    管理与发现
                  </span>
                </div>
              </div>
            </div>
          </div>

          {/* 下方：所有公众号文章列表 */}
          <div className="flex flex-col pt-1">
            <div className="flex items-center justify-between border-b border-border/60 pb-2 mb-1">
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-foreground">所有文章列表</span>
                {selectedAccountId && (
                  <button
                    onClick={() => setSelectedAccountId(null)}
                    className="text-[11px] text-primary hover:underline"
                  >
                    (清除筛选，查看全部)
                  </button>
                )}
              </div>
              <span className="text-[11px] text-muted-foreground">
                共 {publishedArticles.length} 篇
              </span>
            </div>

            {publishedArticles.length === 0 ? (
              <div className="flex flex-col items-center justify-center h-64 text-muted-foreground mt-4">
                <Newspaper size={32} className="mb-3 opacity-25" />
                <p className="text-sm">暂无文章</p>
                <p className="text-xs mt-1.5 opacity-70">
                  {selectedAccountId ? "该公众号暂无发布的文章" : "公众号文章会显示在这里"}
                </p>
              </div>
            ) : (
              <div className="flex flex-col">
                {publishedArticles.map((article) => {
                  const acc = accountOf(article);
                  return (
                    <article
                      key={article.id}
                      role="button"
                      tabIndex={0}
                      onClick={() => {
                        setSelectedArticle(article);
                        const next = new URLSearchParams(searchParams);
                        next.set("articleId", article.id);
                        setSearchParams(next);
                      }}
                      onKeyDown={(event) => {
                        if (event.key === "Enter" || event.key === " ") {
                          event.preventDefault();
                          setSelectedArticle(article);
                          const next = new URLSearchParams(searchParams);
                          next.set("articleId", article.id);
                          setSearchParams(next);
                        }
                      }}
                      className="group flex min-h-[110px] cursor-pointer flex-row items-center justify-between border-b border-border/60 px-2 py-4 outline-none transition-colors hover:bg-muted/20 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary/30 sm:px-3"
                    >
                      <div className="flex flex-col flex-1 bg-transparent pr-4 sm:pr-6 min-w-0">
                        <div className="flex items-center justify-between mb-2">
                          <div className="flex items-center space-x-2 min-w-0">
                            <Avatar
                              agentId={acc?.agentId || article.agentId}
                              agentName={
                                acc?.agentName ||
                                article.metadata?.agentName ||
                                article.agentId
                              }
                              src={acc?.avatar || article.metadata?.avatar}
                              size={20}
                            />
                            <span className="text-xs font-medium text-foreground/75 truncate">
                              {acc?.name || DEFAULT_ACCOUNT_NAME}
                            </span>
                            <span className="text-[11px] text-muted-foreground/50 truncate hidden sm:inline">
                              · {article.metadata?.agentName || article.agentId}
                            </span>
                          </div>
                          <span className="text-[11px] text-muted-foreground/70 flex-shrink-0">
                            {formatDate(article.publishedAt)}
                          </span>
                        </div>
                        <h3 className="font-semibold text-foreground text-[15px] leading-snug group-hover:text-primary transition-colors">
                          {article.title}
                        </h3>
                        <p className="mt-1.5 text-xs sm:text-[13px] text-muted-foreground line-clamp-2 leading-5">
                          {article.summary || article.content?.substring(0, 100) + "..."}
                        </p>
                      </div>

                      {article.coverImage && (
                        <div className="w-[112px] h-[72px] sm:w-[152px] sm:h-[96px] bg-muted/20 relative overflow-hidden flex-shrink-0 rounded-md ml-2">
                          <img
                            src={article.coverImage}
                            alt="Cover"
                            className="w-full h-full object-cover"
                          />
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* ── 右侧订阅弹窗抽屉：使用 createPortal 挂载到 body，z-[9999] 彻底覆盖左侧侧边栏 ── */}
      {drawerOpen &&
        createPortal(
          <SubscriptionDrawer
            isDigestSubscribed={isDigestSubscribed}
            isRefreshingDaily={isRefreshingDaily}
            onToggleDigestSubscription={handleToggleDigestSubscription}
            onRefreshDaily={handleRefreshDaily}
            onClose={() => setDrawerOpen(false)}
          />,
          document.body
        )}
    </div>
  );
}

// ── 右侧滑出的订阅抽屉组件（极简设计，去除非必要文字与模块） ──────────────────
function SubscriptionDrawer({
  isDigestSubscribed,
  isRefreshingDaily,
  onToggleDigestSubscription,
  onRefreshDaily,
  onClose,
}: {
  isDigestSubscribed: boolean;
  isRefreshingDaily: boolean;
  onToggleDigestSubscription: () => void;
  onRefreshDaily: () => void;
  onClose: () => void;
}) {
  return (
    <div className="fixed inset-0 z-[9999] overflow-hidden flex justify-end">
      {/* 全屏暗色遮罩：彻底覆盖整个视口（包含左侧导航栏） */}
      <div
        className="fixed inset-0 bg-black/45 backdrop-blur-sm transition-opacity"
        onClick={onClose}
      />

      {/* 右侧抽屉卡片面板 */}
      <div
        className="relative w-full max-w-md bg-background border-l border-border shadow-2xl h-full flex flex-col z-10 animate-in slide-in-from-right duration-200"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 抽屉头部 */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-border/60">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-primary/10 flex items-center justify-center text-primary">
              <Rss size={16} />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-foreground">公众号订阅</h2>
              <p className="text-[11px] text-muted-foreground">关注官方精选资讯与深度专栏</p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="flex size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground transition-colors"
            aria-label="关闭"
          >
            <X size={16} />
          </button>
        </div>

        {/* 抽屉主体：保持极简、纯净 */}
        <div className="flex-1 overflow-y-auto chat-message-scrollbar p-5 space-y-4">
          <div className="flex items-center justify-between text-xs font-semibold text-foreground/80">
            <span className="flex items-center gap-1.5">
              <Sparkles size={13} className="text-amber-500" />
              <span>官方推荐公众号</span>
            </span>
            <span className="text-[10px] text-muted-foreground font-normal">
              默认未订阅
            </span>
          </div>

          {/* AI 前沿智阅卡片 */}
          <div className="p-4 rounded-xl border border-border/80 bg-card/60 hover:bg-card transition-all space-y-3.5 shadow-sm">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-3">
                <OfficialDigestAvatar size={44} />
                <div>
                  <div className="flex items-center gap-1.5">
                    <h3 className="text-sm font-semibold text-foreground">AI 前沿智阅</h3>
                    <span className="px-1.5 py-0.2 rounded text-[9px] font-medium bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
                      官方
                    </span>
                  </div>
                  <div className="flex items-center gap-1 text-[11px] text-muted-foreground mt-0.5">
                    <Clock size={11} className="text-muted-foreground/70" />
                    <span>每日 09:00 定时推送</span>
                  </div>
                </div>
              </div>

              {/* 订阅切换按钮 */}
              <button
                onClick={onToggleDigestSubscription}
                className={`group/drawerBtn px-3 py-1.5 rounded-lg text-xs font-medium flex items-center gap-1.5 transition-all cursor-pointer ${isDigestSubscribed
                    ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30 hover:bg-rose-500/10 hover:text-rose-600 hover:border-rose-500/20"
                    : "bg-primary text-primary-foreground hover:bg-primary/90 shadow-sm"
                  }`}
                title={isDigestSubscribed ? "点击取消订阅" : "订阅公众号"}
              >
                {isDigestSubscribed ? (
                  <>
                    <Check size={13} className="group-hover/drawerBtn:hidden" />
                    <X size={13} className="hidden group-hover/drawerBtn:inline text-rose-500" />
                    <span className="group-hover/drawerBtn:hidden">已订阅</span>
                    <span className="hidden group-hover/drawerBtn:inline">取消订阅</span>
                  </>
                ) : (
                  <>
                    <Plus size={13} />
                    <span>订阅</span>
                  </>
                )}
              </button>
            </div>

            <p className="text-xs text-muted-foreground leading-relaxed">
              汇聚全网最新 AI 科技动向、精选开源项目与行业深度突破，每天早晨 09:00 为您智能排版送达。
            </p>

            {/* 底部：来源与立即刷新 */}
            <div className="pt-2.5 border-t border-border/40 flex items-center justify-between">
              <span className="text-[11px] text-muted-foreground">
                数据来源：aihot.news 每日精选
              </span>
              <button
                onClick={onRefreshDaily}
                disabled={isRefreshingDaily}
                className="flex items-center gap-1 px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground rounded-md hover:bg-muted/70 transition-colors disabled:opacity-50"
                title="立即拉取刷新最新日报"
              >
                <RefreshCw size={12} className={isRefreshingDaily ? "animate-spin" : ""} />
                <span>{isRefreshingDaily ? "刷新中..." : "立即刷新"}</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

