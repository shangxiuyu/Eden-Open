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

export const SEARCH_SELECTED_AGENTS_KEY = "eden.search.selectedAgentIds";
export const SEARCH_SUMMARIZER_KEY = "eden.search.summarizerId";
export const EMPTY_SEARCH_MESSAGES = [];

export function SearchAgentAvatar({ agentId, agentType, avatar, name, url }) {
  return (
    <AgentAvatar
      agentId={agentId}
      agentType={agentType}
      avatar={avatar}
      name={name}
      url={url}
      size={24}
      imageClassName="w-full h-full object-cover"
      brandClassName="p-0.5"
      textClassName="text-base"
    />
  );
}

/** 搜索框左侧的参与 AI 头像堆叠（无选择时显示一个虚线 "+" 占位），点击打开选择弹层。 */
export function AgentFacepile({ agentIds, agentsById, onClick }) {
  const shown = agentIds.slice(0, 3);
  const extra = agentIds.length - shown.length;
  return (
    <button
      type="button"
      onClick={onClick}
      title="选择参与搜索的 AI"
      className="flex items-center shrink-0 pl-1 pr-1.5 rounded-lg hover:bg-muted/60 transition-colors"
    >
      {shown.length === 0 ? (
        <div className="w-6 h-6 rounded-full border-2 border-dashed border-muted-foreground/40 flex items-center justify-center">
          <Plus className="w-3 h-3 text-muted-foreground/60" />
        </div>
      ) : (
        <div className="flex -space-x-2">
          {shown.map((id) => {
            const agent = agentsById[id];
            return (
              <div
                key={id}
                className="w-6 h-6 rounded-full overflow-hidden bg-muted ring-2 ring-background flex items-center justify-center"
              >
                <SearchAgentAvatar
                  agentId={agent?.id || id}
                  agentType={agent?.type}
                  avatar={agent?.avatar}
                  name={agent?.name}
                  url={agent?.metadata?.url}
                />
              </div>
            );
          })}
          {extra > 0 && (
            <div className="w-6 h-6 rounded-full bg-muted ring-2 ring-background flex items-center justify-center text-[9px] font-medium text-muted-foreground">
              +{extra}
            </div>
          )}
        </div>
      )}
    </button>
  );
}

/** 参与搜索的 AI 选择弹层：高亮列表 + （多选时）指定总结者。锚定在搜索框下方。 */
export function AgentPickerPopover({ candidateAgents, selectedIds, toggleAgent, summarizerId, setSummarizerId, onClose }) {
  return (
    <>
      <div className="fixed inset-0 z-40" onClick={onClose} />
      <div className="absolute left-0 top-full mt-2 z-50 w-[min(92vw,440px)] max-h-[70vh] overflow-y-auto nice-scrollbar rounded-2xl border border-border/50 bg-popover shadow-2xl p-3 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <Users className="w-3.5 h-3.5" />
            <span>选择参与搜索的 AI（可多选）</span>
          </div>
          <button type="button" onClick={onClose} className="text-muted-foreground hover:text-foreground">
            <X className="w-4 h-4" />
          </button>
        </div>
        {candidateAgents.length === 0 ? (
          <p className="text-xs text-muted-foreground/70 py-4">还没有可用的 Agent，先去「Agent」页添加一个吧。</p>
        ) : (
          <div className="grid grid-cols-[repeat(auto-fit,minmax(128px,1fr))] gap-1.5">
            {candidateAgents.map((agent) => {
              const checked = selectedIds.includes(agent.id);
              return (
                <button
                  key={agent.id}
                  type="button"
                  aria-pressed={checked}
                  onClick={() => toggleAgent(agent.id)}
                  className={cn(
                    "flex h-10 items-center gap-2 rounded-lg border px-2 text-left transition-all",
                    checked
                      ? "border-primary/70 bg-primary/20 text-foreground shadow-[inset_0_0_0_1px_hsl(var(--primary)/0.18)]"
                      : "border-border/40 bg-card/40 text-foreground/90 hover:bg-card/70 hover:border-border/60"
                  )}
                >
                  <div
                    className={cn(
                      "w-6 h-6 rounded-md overflow-hidden bg-muted/50 flex items-center justify-center shrink-0 transition-shadow",
                      checked && "shadow-[0_0_0_2px_hsl(var(--primary)/0.28)]"
                    )}
                  >
                    <SearchAgentAvatar
                      agentId={agent.id}
                      agentType={agent.type}
                      avatar={agent.avatar}
                      name={agent.name}
                      url={agent.metadata?.url}
                    />
                  </div>
                  <span className={cn("min-w-0 flex-1 truncate text-[11px] font-medium", checked && "font-semibold")}>
                    {agent.name}
                  </span>
                </button>
              );
            })}
          </div>
        )}
        {selectedIds.length > 1 && (
          <div className="space-y-2">
            <div className="text-xs font-medium text-muted-foreground">由谁来综合总结大家的搜索结果？</div>
            <div className="flex flex-wrap gap-2">
              {selectedIds.map((id) => {
                const agent = candidateAgents.find((a) => a.id === id);
                if (!agent) return null;
                const active = summarizerId === id;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setSummarizerId(id)}
                    className={cn(
                      "px-3 py-1.5 rounded-full text-xs font-medium border transition-colors",
                      active
                        ? "border-primary bg-primary text-primary-foreground"
                        : "border-border/50 bg-card/40 text-muted-foreground hover:bg-card/70"
                    )}
                  >
                    {agent.name}
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </>
  );
}

/** 单个 AI 的搜索结果卡片（思考中/已完成 + markdown 内容），可被引用点击高亮定位。 */
export function SearchResultCard({ agent, message, cardRef, highlighted }) {
  const isStreaming = !!message?.isStreaming;
  return (
    <div
      ref={cardRef}
      className={cn(
        "rounded-2xl border bg-card/60 p-4 flex flex-col h-[340px] transition-shadow duration-500",
        highlighted ? "border-primary ring-2 ring-primary/40" : "border-border/40"
      )}
    >
      <div className="flex items-center gap-2 flex-shrink-0 pb-2">
        <div className="w-6 h-6 rounded-lg overflow-hidden bg-muted/50 flex items-center justify-center shrink-0">
          <SearchAgentAvatar
            agentId={agent?.id}
            agentType={agent?.type}
            avatar={agent?.avatar}
            name={agent?.name}
            url={agent?.metadata?.url}
          />
        </div>
        <span className="text-xs font-semibold">{agent?.name || "Agent"}</span>
        {isStreaming ? (
          <span className="flex items-center gap-1 text-[10px] text-muted-foreground ml-auto shrink-0">
            <Loader2 className="w-3 h-3 animate-spin" /> 思考中
          </span>
        ) : message ? (
          <span className="text-[10px] text-muted-foreground/70 ml-auto shrink-0">已完成</span>
        ) : null}
      </div>
      <div className="flex-1 min-h-0 overflow-y-auto nice-scrollbar pr-1 text-[13px] leading-relaxed text-foreground/90 break-words">
        {message ? (
          <MarkdownView content={message.content || ""} variant="agent" />
        ) : (
          <span className="text-muted-foreground/60 text-xs">等待响应…</span>
        )}
      </div>
    </div>
  );
}

/**
 * 搜一搜：勾选多个 AI 并行搜索同一个问题，各自用自己的能力（含内置联网搜索）
 * 独立作答；若勾选了 2 个及以上，再指定其中一个来综合总结所有人的结果。
 * 实现上复用现成的群聊基础设施——创建一个 kind=search 的群聊会话，用
 * "@所有AI" 触发全员并行响应，全部出结果后由后端自动 @ 总结者做一次综合总结。
 */
export function SearchView({ isMobile, onBack }) {
  const agents = useEdenStore((state) => state.agents) || [];
  const sessions = useEdenStore((state) => state.sessions) || [];
  const activeSessionId = useEdenStore((state) => state.activeSessionId);
  const setActiveSessionId = useEdenStore((state) => state.setActiveSessionId);

  const [query, setQuery] = useState("");
  const [selectedIds, setSelectedIds] = useState(() => {
    try {
      const raw = JSON.parse(localStorage.getItem(SEARCH_SELECTED_AGENTS_KEY) || "[]");
      return Array.isArray(raw) ? raw : [];
    } catch {
      return [];
    }
  });
  const [summarizerId, setSummarizerId] = useState(() => {
    try {
      return localStorage.getItem(SEARCH_SUMMARIZER_KEY) || "";
    } catch {
      return "";
    }
  });
  const pendingSearchRef = useRef(null);
  const prevActiveSessionRef = useRef(activeSessionId);

  // 搜索结果就地展示：移动端和桌面端都在本页从居中搜索框平滑过渡到结果态。
  const [phase, setPhase] = useState("idle"); // idle | results
  const [pickerOpen, setPickerOpen] = useState(false);
  const [resultSessionId, setResultSessionId] = useState(null);
  const [activeSearchAgentIds, setActiveSearchAgentIds] = useState([]);
  const [activeSummarizerId, setActiveSummarizerId] = useState("");
  const [showRawCards, setShowRawCards] = useState(false);
  const [highlightAgentId, setHighlightAgentId] = useState(null);
  const cardRefs = useRef({});

  // 候选 AI：排除隐藏的 ws-bridge 之类的内部辅助 agent
  const candidateAgents = useMemo(
    () => agents.filter((a) => a?.id && a.id !== "ws-bridge" && a.name !== "ws-bridge"),
    [agents]
  );
  const agentsById = useMemo(
    () => Object.fromEntries(candidateAgents.map((a) => [a.id, a])),
    [candidateAgents]
  );

  useEffect(() => {
    // 已选 agent 若已被删除，清理掉，避免提交时带上无效 id
    setSelectedIds((prev) => prev.filter((id) => candidateAgents.some((a) => a.id === id)));
  }, [candidateAgents]);

  useEffect(() => {
    localStorage.setItem(SEARCH_SELECTED_AGENTS_KEY, JSON.stringify(selectedIds));
    // 总结者必须是已选成员之一；只剩 1 个或没选时不需要总结者
    if (selectedIds.length < 2) {
      if (summarizerId) setSummarizerId("");
      return;
    }
    if (!selectedIds.includes(summarizerId)) {
      setSummarizerId(selectedIds[0]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedIds]);

  useEffect(() => {
    localStorage.setItem(SEARCH_SUMMARIZER_KEY, summarizerId || "");
  }, [summarizerId]);

  const toggleAgent = (id) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const canSubmit = query.trim().length > 0 && selectedIds.length > 0;

  const handleSearch = () => {
    if (!canSubmit) return;
    const q = query.trim();
    const isMulti = selectedIds.length > 1;
    pendingSearchRef.current = {
      query: q,
      isMulti,
      agentIds: selectedIds,
      summarizerId: isMulti ? summarizerId : "",
    };
    setPickerOpen(false);
    setResultSessionId(null);
    setActiveSearchAgentIds(selectedIds);
    setActiveSummarizerId(isMulti ? summarizerId : "");
    setShowRawCards(false);
    setHighlightAgentId(null);
    setPhase("results");
    wsClient.send({
      type: "create_session",
      data: {
        type: "group",
        agentIds: selectedIds,
        name: `🔎 ${q.slice(0, 40)}`,
        kind: "search",
        query: q,
        summarizerId: isMulti ? summarizerId : undefined,
      },
    });
  };

  // create_session 的 ack 会把 activeSessionId 设成新会话；一旦观察到它变化，
  // 就把刚才的查询作为第一条消息发进去（多选时加 "@所有AI" 触发全员并行响应）。
  // 搜一搜就地切到结果视图（搜索框动画收到顶部），不打开聊天室。
  useEffect(() => {
    if (pendingSearchRef.current && activeSessionId && activeSessionId !== prevActiveSessionRef.current) {
      const { query: q, isMulti, agentIds, summarizerId: sId } = pendingSearchRef.current;
      pendingSearchRef.current = null;
      const content = isMulti ? `@所有AI 帮我搜索一下：${q}` : q;
      wsClient.send({ type: "message", data: { sessionId: activeSessionId, content } });
      setResultSessionId(activeSessionId);
      setActiveSearchAgentIds(agentIds);
      setActiveSummarizerId(isMulti ? sId : "");
      setShowRawCards(false);
      setHighlightAgentId(null);
      setPhase("results");
      // 搜一搜是就地展示，不是真的"打开了这个会话"——恢复成搜索前的
      // activeSessionId，避免这个纯后端实现细节污染「聊天室」当前打开的会话
      // （否则 ChatList 的"始终显示当前活动会话"规则会让它冒出来）。
      setActiveSessionId(prevActiveSessionRef.current || null);
    }
    prevActiveSessionRef.current = activeSessionId;
  }, [activeSessionId, setActiveSessionId]);

  const searchHistory = useMemo(() => {
    return sessions
      .filter((s) => s?.metadata?.kind === "search")
      .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));
  }, [sessions]);

  const openHistoryItem = (session) => {
    // 就地展示历史搜索时不会挂载 ChatList（它才是平时负责按 activeSessionId
    // 拉取 message_history 的地方），这里得自己补一次，否则卡片会一直显示"等待响应"
    // 的空态——不是重新搜索，只是这个会话的历史消息压根还没进 store。
    wsClient.getMessageHistory(session.id);
    setResultSessionId(session.id);
    setActiveSearchAgentIds(session.memberIds || []);
    setActiveSummarizerId(session.metadata?.summarizer_id || "");
    setShowRawCards(false);
    setHighlightAgentId(null);
    setPhase("results");
  };

  const resetToIdle = () => {
    setPhase("idle");
    setResultSessionId(null);
    setActiveSearchAgentIds([]);
    setActiveSummarizerId("");
    setShowRawCards(false);
    setHighlightAgentId(null);
  };

  // 桌面端结果视图：从会话消息里拆出「总结前每位 AI 的原始回答」与「总结者在
  // 指令消息之后给出的综合总结」。单 agent 搜索没有总结指令，直接把它的回答当主结果。
  const resultMessages =
    useEdenStore((state) => (resultSessionId ? state.messages.get(resultSessionId) : null)) ||
    EMPTY_SEARCH_MESSAGES;

  const { rawByAgent, summaryMessage } = useMemo(() => {
    const directiveIdx = resultMessages.findIndex((m) => m?.search_directive);
    const raw = {};
    const scanEnd = directiveIdx === -1 ? resultMessages.length : directiveIdx;
    for (let i = 0; i < scanEnd; i++) {
      const m = resultMessages[i];
      if (!m || m.isUser || !m.senderId) continue;
      raw[m.senderId] = m;
    }
    let summary = null;
    if (directiveIdx !== -1) {
      for (let i = directiveIdx + 1; i < resultMessages.length; i++) {
        const m = resultMessages[i];
        if (m && m.senderId === activeSummarizerId) summary = m;
      }
    }
    return { rawByAgent: raw, summaryMessage: summary };
  }, [resultMessages, activeSummarizerId]);

  const isSingleAgent = activeSearchAgentIds.length <= 1;

  const citedAgentIds = useMemo(() => {
    if (!summaryMessage) return [];
    const text = (summaryMessage.content || "").toLowerCase();
    return activeSearchAgentIds.filter((id) => {
      if (id === activeSummarizerId) return false;
      const nm = agentsById[id]?.name;
      return !!nm && text.includes(nm.toLowerCase());
    });
  }, [summaryMessage, activeSearchAgentIds, activeSummarizerId, agentsById]);

  const handleCiteClick = (agentId) => {
    setShowRawCards(true);
    setHighlightAgentId(agentId);
    requestAnimationFrame(() => {
      setTimeout(() => {
        cardRefs.current[agentId]?.scrollIntoView({ behavior: "smooth", block: "center" });
      }, 60);
    });
    setTimeout(() => setHighlightAgentId((cur) => (cur === agentId ? null : cur)), 1800);
  };

  const searchBox = (
    <div className="relative">
      <div className="flex items-center gap-1 h-11 bg-card/60 pl-1.5 pr-1.5 rounded-xl border border-border/40 focus-within:ring-2 focus-within:ring-primary/20 transition-all">
        <AgentFacepile agentIds={selectedIds} agentsById={agentsById} onClick={() => setPickerOpen((v) => !v)} />
        <input
          placeholder="想搜点什么？"
          className="flex-1 bg-transparent border-none outline-none text-sm px-2"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") handleSearch();
          }}
        />
        <Button size="sm" className="rounded-lg shrink-0" disabled={!canSubmit} onClick={handleSearch}>
          开始搜索
        </Button>
      </div>
      {pickerOpen && (
        <AgentPickerPopover
          candidateAgents={candidateAgents}
          selectedIds={selectedIds}
          toggleAgent={toggleAgent}
          summarizerId={summarizerId}
          setSummarizerId={setSummarizerId}
          onClose={() => setPickerOpen(false)}
        />
      )}
    </div>
  );

  const historyList = (
    <div className="space-y-2.5">
      <div className="text-xs font-medium text-muted-foreground">搜索历史</div>
      {searchHistory.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-14 gap-2 text-muted-foreground">
          <Search className="w-8 h-8 opacity-30" />
          <p className="text-xs opacity-70">还没有搜索记录</p>
        </div>
      ) : (
        <div className="space-y-1.5">
          {searchHistory.map((session) => {
            const memberIds = session.memberIds || [];
            const memberNames = memberIds
              .map((id) => candidateAgents.find((a) => a.id === id)?.name)
              .filter(Boolean);
            return (
              <button
                key={session.id}
                type="button"
                onClick={() => openHistoryItem(session)}
                className="w-full text-left px-3 py-2.5 rounded-xl border border-transparent hover:border-border/50 hover:bg-card/50 transition-colors"
              >
                <div className="text-[13px] font-medium truncate">
                  {session.metadata?.query || session.name}
                </div>
                <div className="text-[11px] text-muted-foreground/80 truncate mt-0.5">
                  {memberNames.length > 0 ? memberNames.join(" · ") : `${memberIds.length} 个 AI`}
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );

  const resultContent = (
    <div className="max-w-3xl mx-auto space-y-4 pt-3">
      {isSingleAgent ? (
        <SearchResultCard
          agent={agentsById[activeSearchAgentIds[0]]}
          message={rawByAgent[activeSearchAgentIds[0]]}
          highlighted={false}
        />
      ) : summaryMessage ? (
        <>
          <div className="rounded-2xl border-2 border-primary/40 bg-primary/5 p-5 space-y-3">
            <div className="flex items-center gap-2">
              <div className="w-7 h-7 rounded-lg overflow-hidden bg-muted/50 flex items-center justify-center shrink-0">
                <SearchAgentAvatar
                  agentId={agentsById[activeSummarizerId]?.id || activeSummarizerId}
                  agentType={agentsById[activeSummarizerId]?.type}
                  avatar={agentsById[activeSummarizerId]?.avatar}
                  name={agentsById[activeSummarizerId]?.name}
                  url={agentsById[activeSummarizerId]?.metadata?.url}
                />
              </div>
              <span className="text-sm font-semibold">
                综合总结 · {agentsById[activeSummarizerId]?.name || "AI"}
              </span>
              {!summaryMessage.content && (
                <span className="flex items-center gap-1 text-[10px] text-muted-foreground ml-auto shrink-0">
                  <Loader2 className="w-3 h-3 animate-spin" /> 总结中
                </span>
              )}
            </div>
            <div className="text-sm leading-relaxed text-foreground/90">
              {summaryMessage.content ? (
                <MarkdownView content={summaryMessage.content} variant="agent" />
              ) : (
                <span className="text-muted-foreground/60 text-xs">正在综合大家的结果…</span>
              )}
            </div>
            {citedAgentIds.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 pt-1">
                <span className="text-[11px] text-muted-foreground/70">引用来源：</span>
                {citedAgentIds.map((id) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => handleCiteClick(id)}
                    className="flex items-center gap-1 px-2 py-1 rounded-full text-[11px] font-medium border border-border/50 bg-card/60 hover:bg-card transition-colors"
                  >
                    <Quote className="w-2.5 h-2.5" />
                    {agentsById[id]?.name}
                  </button>
                ))}
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={() => setShowRawCards((v) => !v)}
            className="w-full flex items-center justify-center gap-1.5 py-2 rounded-xl border border-dashed border-border/50 text-xs text-muted-foreground hover:bg-card/40 transition-colors"
          >
            <ChevronDown className={cn("w-3.5 h-3.5 transition-transform", showRawCards && "rotate-180")} />
            {showRawCards ? "收起" : "查看"}各 AI 的搜索原文（{activeSearchAgentIds.length}）
          </button>

          {showRawCards && (
            <div className="grid sm:grid-cols-2 gap-3">
              {activeSearchAgentIds.map((id) => (
                <SearchResultCard
                  key={id}
                  agent={agentsById[id]}
                  message={rawByAgent[id]}
                  cardRef={(el) => {
                    cardRefs.current[id] = el;
                  }}
                  highlighted={highlightAgentId === id}
                />
              ))}
            </div>
          )}
        </>
      ) : (
        <div className="grid sm:grid-cols-2 gap-3">
          {activeSearchAgentIds.map((id) => (
            <SearchResultCard key={id} agent={agentsById[id]} message={rawByAgent[id]} highlighted={false} />
          ))}
        </div>
      )}
    </div>
  );

  if (isMobile) {
    return (
      <MobileSubpageShell
        title="搜一搜"
        subtitle="让多个 AI 并行搜索，再由一个 AI 综合总结"
        onBack={onBack}
        contentClassName="px-4 pb-8"
      >
        <div className="min-h-full flex flex-col">
          {phase === "results" && (
            <button
              type="button"
              onClick={resetToIdle}
              className="flex items-center gap-1 text-sm font-medium text-muted-foreground hover:text-foreground pt-3 flex-shrink-0 w-fit"
            >
              <ChevronLeft className="w-4 h-4" /> 新的搜索
            </button>
          )}
          <motion.div
            layout
            className={cn(
              "flex flex-col items-center flex-shrink-0",
              phase === "idle" ? "min-h-[52vh] justify-center" : "justify-start pt-3"
            )}
          >
            <motion.div layout className="w-full max-w-2xl">
              {searchBox}
            </motion.div>
          </motion.div>
          {phase === "idle" ? (
            <div className="w-full max-w-2xl mx-auto pb-8">{historyList}</div>
          ) : (
            <div className="flex-1 min-h-0">{resultContent}</div>
          )}
        </div>
      </MobileSubpageShell>
    );
  }

  return (
    <div className="flex flex-col h-full relative">
      {phase === "results" && (
        <button
          type="button"
          onClick={resetToIdle}
          className="flex items-center gap-1 text-sm font-medium text-muted-foreground hover:text-foreground px-2 md:px-0 pt-1 flex-shrink-0 w-fit"
        >
          <ChevronLeft className="w-4 h-4" /> 新的搜索
        </button>
      )}

      <div
        className={cn(
          "flex flex-col items-center px-2 md:px-0 flex-shrink-0",
          phase === "idle" ? "flex-1 justify-center" : "justify-start pt-2"
        )}
      >
        <motion.div layout className="w-full max-w-2xl">
          <AnimatePresence>
            {phase === "idle" && (
              <motion.div
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -8 }}
                className="text-center mb-5"
              >
                <h1 className="text-3xl font-bold tracking-tight">搜一搜</h1>
                <p className="text-muted-foreground text-sm mt-1">
                  让多个 AI 并行搜索，再由一个 AI 综合总结
                </p>
              </motion.div>
            )}
          </AnimatePresence>
          {searchBox}
        </motion.div>
      </div>

      {phase === "idle" ? (
        <div className="flex-1 overflow-y-auto pb-8 px-2 md:px-0">
          <div className="max-w-2xl mx-auto pt-6">
            {historyList}
          </div>
        </div>
      ) : (
        <div className="flex-1 overflow-y-auto pb-8 px-2 md:px-0">
          {resultContent}
        </div>
      )}
    </div>
  );
}
