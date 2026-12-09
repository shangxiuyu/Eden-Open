/**
 * INPUT: 无（读 useSeedStore / useEdenStore / window.ahubCapture）
 * OUTPUT: Seed（对话采集）顶部筛选 + 多列小卡片网格 + 分页外部检索 + 来源采集管理与对话详情阅读页
 * POS: /seed 路由，从「我的」进入
 * PROTOCOL: 变更时更新头部并检查 pages/CLAUDE.md
 *
 * Seed = 把用户与已入驻 AI 的对话作为重要资源采集下来（仅存本机），作为 Tree 的种子。
 * 注意：开启 Tree 沉淀后，被沉淀的内容会随提炼请求发送给用户配置的模型服务。
 * 布局：顶部整合搜索、AI 来源、时间范围、沉淀状态筛选与采集管理入口；下方为响应式多列小卡片网格，
 * 外部客户端历史通过 /api/seed/external/sources 与 /api/seed/external/conversations 按需分页与全库检索。
 */
import React from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  Calendar,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock3,
  Code2,
  Eye,
  Filter,
  Loader2,
  MessageSquareText,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { useEdenStore } from "@/store/useEdenStore";
import { useSeedStore, captureKeyForAgent } from "@/store/useSeedStore";
import { sessionHistoryDB } from "@/services/storage/sessionHistory";
import { wsClient } from "@/utils/WebSocketClient";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { MarkdownView } from "@/components/common/MarkdownView";
import { MobilePageHeader } from "@/components/common/MobilePageHeader";
import { AgentAvatar as StandardAgentAvatar } from "@/components/common/AgentAvatar";

const EDEN_ROOM_CAPTURE_KEY = "eden-room";
const GROUP_SOURCE_ID = "__eden_groups__";
const EXTERNAL_CAPTURE_PREFIX = "external:";
const EXTERNAL_PAGE_SIZE = 60;

const TIME_RANGE_OPTIONS = [
  { key: "all", label: "全部时间" },
  { key: "today", label: "今天" },
  { key: "7d", label: "近 7 天" },
  { key: "30d", label: "近 30 天" },
  { key: "90d", label: "近 3 个月" },
  { key: "year", label: "今年" },
];

const STATUS_FILTER_OPTIONS = [
  { key: "all", label: "全部状态" },
  { key: "todo", label: "待沉淀" },
  { key: "partial", label: "有新内容" },
  { key: "done", label: "已沉淀" },
];

const SOURCE_KIND_OPTIONS = [
  { key: "all", label: "全部" },
  { key: "cli", label: "本地" },
  { key: "web", label: "网页 AI" },
  { key: "group", label: "群聊" },
];

function externalMessageCacheKey(source, convId) {
  return `${source || ""}\u001f${convId || ""}`;
}

function capApi() {
  return typeof window !== "undefined" ? window.ahubCapture : undefined;
}

function isWebAgent(agent) {
  return agent?.type === "web" || agent?.category === "web";
}

function seedLookupKey(captureKey, convId) {
  return `${captureKey}\u001f${convId}`;
}

function conversationUniqueKey(item) {
  if (!item) return "";
  const agentPart = item.agent?.id || "unknown";
  const capPart = item.captureKey || "";
  return `${agentPart}\u001f${capPart}\u001f${item.convId || ""}`;
}

export function SeedPage() {
  const navigate = useNavigate();
  const agents = useEdenStore((s) => s.agents);
  const sessions = useEdenStore((s) => s.sessions);
  const storeMessages = useEdenStore((s) => s.messages);
  const { enabled, setEnabled, disabledIds, setAuthorized } = useSeedStore();

  // 顶部筛选条件
  const [sourceKind, setSourceKind] = React.useState("all"); // "all" | "web" | "cli" | "group"
  const [selectedAgentId, setSelectedAgentId] = React.useState("all"); // "all" | agent.id
  const [timeRange, setTimeRange] = React.useState("all");
  const [statusFilter, setStatusFilter] = React.useState("all");
  const [query, setQuery] = React.useState("");
  const [submittedQuery, setSubmittedQuery] = React.useState("");
  const isComposingRef = React.useRef(false);

  // 数据源状态
  const [sourceData, setSourceData] = React.useState({}); // agentId -> conversations (web capture)
  const [nativeMessagesMap, setNativeMessagesMap] = React.useState({}); // sessionId -> messages
  const [externalSources, setExternalSources] = React.useState([]); // 本机外部客户端元信息（轻量）
  const [externalFeedState, setExternalFeedState] = React.useState({
    items: [],
    total: 0,
    hasMore: false,
    loading: false,
  });
  const [externalPagesBySource, setExternalPagesBySource] = React.useState({}); // source -> { items, total, hasMore, loading }
  const [externalSearchState, setExternalSearchState] = React.useState({
    query: "",
    sourceKey: "",
    items: [],
    total: 0,
    hasMore: false,
    sourceCounts: {},
    loading: false,
  });
  const [externalMessagesMap, setExternalMessagesMap] = React.useState({});
  const [externalLoading, setExternalLoading] = React.useState(false);
  const [externalDetailLoadingKey, setExternalDetailLoadingKey] = React.useState(null);
  const [excludedRoomIds, setExcludedRoomIds] = React.useState([]);
  const [seedState, setSeedState] = React.useState({});
  const [visibleConvLimit, setVisibleConvLimit] = React.useState(60);

  // 弹窗状态
  const [activeConvKey, setActiveConvKey] = React.useState(null);
  const [detailOpen, setDetailOpen] = React.useState(false);
  const [captureSettingsOpen, setCaptureSettingsOpen] = React.useState(false);

  // 输入即搜防抖（200ms），支持输入法拼音合成保护
  React.useEffect(() => {
    if (isComposingRef.current) return;
    const trimmed = query.trim();
    if (!trimmed) {
      setSubmittedQuery("");
      return;
    }
    const timer = setTimeout(() => {
      setSubmittedQuery(trimmed);
    }, 200);
    return () => clearTimeout(timer);
  }, [query]);

  const nativeAvailable = !!capApi();

  const allAgents = React.useMemo(
    () => (agents || []).filter((a) => a && a.id),
    [agents]
  );

  const webAgents = React.useMemo(
    () => allAgents.filter(isWebAgent),
    [allAgents]
  );

  const cliAgents = React.useMemo(
    () => allAgents.filter((a) => !isWebAgent(a)),
    [allAgents]
  );

  const refreshCollections = React.useCallback(async () => {
    const api = capApi();
    if (!api) return;
    const next = {};
    for (const a of webAgents) {
      try {
        const res = await api.get(captureKeyForAgent(a.id));
        next[a.id] = res?.conversations || [];
      } catch {
        next[a.id] = [];
      }
    }
    setSourceData(next);
  }, [webAgents]);

  React.useEffect(() => {
    refreshCollections();
  }, [refreshCollections]);

  const refreshSeedState = React.useCallback(async () => {
    try {
      const res = await fetch("/api/seed/conversations?limit=500");
      const data = await res.json();
      if (!data?.success) return;
      const next = {};
      for (const item of data.conversations || []) {
        next[seedLookupKey(item.captureKey, item.conversationId)] = item;
      }
      setSeedState(next);
    } catch {
      /* 沉淀进度只是附带信息 */
    }
  }, []);

  React.useEffect(() => {
    refreshSeedState();
  }, [refreshSeedState]);

  // 全局外部对话分页拉取（默认流）
  const fetchExternalFeedPage = React.useCallback(async ({ offset = 0, append = false, refresh = false } = {}) => {
    setExternalFeedState((prev) => ({
      items: append ? prev.items : prev.items,
      total: prev.total,
      hasMore: prev.hasMore,
      loading: true,
    }));
    try {
      const qs = new URLSearchParams({
        offset: String(offset),
        limit: String(EXTERNAL_PAGE_SIZE),
      });
      if (refresh) qs.set("refresh", "true");
      const res = await fetch(`/api/seed/external/conversations?${qs.toString()}`);
      const data = await res.json();
      if (!data?.success) return;
      if (Array.isArray(data.sources)) {
        setExternalSources(data.sources);
      }
      const incoming = Array.isArray(data.conversations) ? data.conversations : [];
      setExternalFeedState((prev) => {
        const base = append ? prev.items : [];
        const seen = new Set(base.map((x) => `${x.source}:${x.convId}`));
        const merged = [...base];
        for (const item of incoming) {
          const k = `${item.source}:${item.convId}`;
          if (item?.convId && !seen.has(k)) {
            seen.add(k);
            merged.push(item);
          }
        }
        return {
          items: merged,
          total: Number(data.total || merged.length),
          hasMore: Boolean(data.hasMore),
          loading: false,
        };
      });
    } catch {
      setExternalFeedState((prev) => ({ ...prev, loading: false }));
    }
  }, []);

  // 按指定外部来源分页拉取
  const fetchExternalSourcePage = React.useCallback(async (source, { offset = 0, append = false } = {}) => {
    if (!source) return;
    setExternalPagesBySource((prev) => ({
      ...prev,
      [source]: {
        items: append ? (prev[source]?.items || []) : (prev[source]?.items || []),
        total: prev[source]?.total || 0,
        hasMore: prev[source]?.hasMore || false,
        loading: true,
      },
    }));
    try {
      const qs = new URLSearchParams({
        source,
        offset: String(offset),
        limit: String(EXTERNAL_PAGE_SIZE),
      });
      const res = await fetch(`/api/seed/external/conversations?${qs.toString()}`);
      const data = await res.json();
      if (!data?.success) return;
      const incoming = Array.isArray(data.conversations) ? data.conversations : [];
      setExternalPagesBySource((prev) => {
        const base = append ? (prev[source]?.items || []) : [];
        const seen = new Set(base.map((x) => x.convId));
        const merged = [...base];
        for (const item of incoming) {
          if (item?.convId && !seen.has(item.convId)) {
            seen.add(item.convId);
            merged.push(item);
          }
        }
        return {
          ...prev,
          [source]: {
            items: merged,
            total: Number(data.total || merged.length),
            hasMore: Boolean(data.hasMore),
            loading: false,
          },
        };
      });
    } catch {
      setExternalPagesBySource((prev) => ({
        ...prev,
        [source]: { ...(prev[source] || { items: [], total: 0, hasMore: false }), loading: false },
      }));
    }
  }, []);

  // 后端全库外部搜索分页拉取
  const fetchExternalSearchPage = React.useCallback(
    async (q, { sourceKey = "", offset = 0, append = false } = {}) => {
      const trimmed = String(q || "").trim();
      if (!trimmed) {
        setExternalSearchState({
          query: "",
          sourceKey: "",
          items: [],
          total: 0,
          hasMore: false,
          sourceCounts: {},
          loading: false,
        });
        return;
      }
      setExternalSearchState((prev) => ({
        ...prev,
        query: trimmed,
        sourceKey,
        items: append ? prev.items : [],
        loading: true,
      }));
      try {
        const qs = new URLSearchParams({
          q: trimmed,
          offset: String(offset),
          limit: String(EXTERNAL_PAGE_SIZE),
        });
        if (sourceKey) qs.set("source", sourceKey);
        const res = await fetch(`/api/seed/external/conversations?${qs.toString()}`);
        const data = await res.json();
        if (!data?.success) return;
        const incoming = Array.isArray(data.conversations) ? data.conversations : [];
        setExternalSearchState((prev) => {
          if (prev.query !== trimmed || prev.sourceKey !== sourceKey) return prev;
          const base = append ? prev.items : [];
          const seen = new Set(base.map((x) => `${x.source}:${x.convId}`));
          const merged = [...base];
          for (const item of incoming) {
            const k = `${item.source}:${item.convId}`;
            if (item?.convId && !seen.has(k)) {
              seen.add(k);
              merged.push(item);
            }
          }
          return {
            query: trimmed,
            sourceKey,
            items: merged,
            total: Number(data.total || merged.length),
            hasMore: Boolean(data.hasMore),
            sourceCounts: data.sourceCounts || prev.sourceCounts || {},
            loading: false,
          };
        });
      } catch {
        setExternalSearchState((prev) => ({ ...prev, loading: false }));
      }
    },
    []
  );

  // 初始化 & 强制刷新外部来源 + 首页外部对话流
  const refreshExternalHistories = React.useCallback(
    async (forceRefresh = false) => {
      setExternalLoading(true);
      try {
        if (forceRefresh) {
          setExternalPagesBySource({});
        }
        await fetchExternalFeedPage({ offset: 0, append: false, refresh: forceRefresh });
      } finally {
        setExternalLoading(false);
      }
    },
    [fetchExternalFeedPage]
  );

  React.useEffect(() => {
    refreshExternalHistories(false);
  }, [refreshExternalHistories]);

  React.useEffect(() => {
    fetch("/api/tree/auto-distill/config")
      .then((res) => res.json())
      .then((data) => {
        if (data?.success && Array.isArray(data?.config?.excluded_room_ids)) {
          setExcludedRoomIds(data.config.excluded_room_ids);
        }
      })
      .catch(() => {});
  }, []);

  React.useEffect(() => {
    const api = capApi();
    if (!api?.onUpdate) return;
    const off = api.onUpdate(() => {
      refreshCollections();
      refreshSeedState();
    });
    return () => {
      try {
        off && off();
      } catch {}
    };
  }, [refreshCollections, refreshSeedState]);

  const seedRecordFor = React.useCallback(
    (agent, conversation) => {
      if (!agent || !conversation) return null;
      if (conversation.isExternal && conversation.captureKey) {
        return seedState[seedLookupKey(conversation.captureKey, conversation.convId)] || null;
      }
      if (!isWebAgent(agent)) {
        return seedState[seedLookupKey(EDEN_ROOM_CAPTURE_KEY, conversation.convId)] || null;
      }
      return seedState[seedLookupKey(captureKeyForAgent(agent.id), conversation.convId)] || null;
    },
    [seedState]
  );

  const [seedResetting, setSeedResetting] = React.useState(false);
  const resetSeedCursor = React.useCallback(
    async (conversationPk) => {
      if (!conversationPk) return;
      setSeedResetting(true);
      try {
        await fetch(`/api/seed/conversations/${encodeURIComponent(conversationPk)}/reset`, {
          method: "POST",
        });
        await refreshSeedState();
      } catch {
        /* 重置失败维持原状 */
      } finally {
        setSeedResetting(false);
      }
    },
    [refreshSeedState]
  );

  const buildSessionConversation = React.useCallback(
    (s, seedRec, fallbackTitle = "本地对话") => {
      const sid = s?.id || seedRec?.conversationId;
      const sMsgs = storeMessages?.get(sid);
      const cachedMsgs = nativeMessagesMap[sid];
      let messages = [];

      if (Array.isArray(sMsgs) && sMsgs.length > 0) {
        messages = sMsgs.map((m) => ({
          id: m.id,
          role: m.sender === "user" || m.isUser ? "user" : "assistant",
          senderName: m.senderName || m.sender || "",
          content: m.content || "",
          timestamp: m.timestamp,
          toolCalls: m.toolCalls,
          toolResults: m.toolResults,
          reasoning: m.reasoning,
        }));
      } else if (Array.isArray(cachedMsgs) && cachedMsgs.length > 0) {
        messages = cachedMsgs;
      } else if (s?.lastMessage?.content) {
        messages = [
          {
            role: s.lastMessage.sender === "user" || s.lastMessage.isUser ? "user" : "assistant",
            senderName: s.lastMessage.senderName || s.lastMessage.sender || "",
            content: s.lastMessage.content,
            timestamp: s.lastMessage.timestamp,
          },
        ];
      }

      const previewText =
        s?.lastMessage?.content || s?.summary || messages[messages.length - 1]?.content || "";
      return {
        convId: sid,
        title: s?.name || seedRec?.title || (previewText ? previewText.slice(0, 40) : fallbackTitle),
        updatedAt: s?.updatedAt || s?.createdAt || seedRec?.sourceUpdatedAt || Date.now(),
        isNativeSession: true,
        sessionId: sid,
        messages,
      };
    },
    [nativeMessagesMap, storeMessages]
  );

  // 辅助：将外部原始会话映射为统一对象
  const mapExternalRaw = React.useCallback(
    (raw) => {
      const cacheKey = externalMessageCacheKey(raw.source, raw.convId);
      const cachedMsgs = externalMessagesMap[cacheKey];
      return {
        convId: raw.convId,
        title: raw.title || `${raw.sourceLabel || raw.source} 对话`,
        preview: raw.preview || raw.title || "",
        updatedAt: raw.updatedAt || Date.now(),
        isExternal: true,
        externalSource: raw.source,
        sourceLabel: raw.sourceLabel || raw.source,
        captureKey: raw.captureKey || `${EXTERNAL_CAPTURE_PREFIX}${raw.source}`,
        messages: Array.isArray(cachedMsgs) ? cachedMsgs : [],
      };
    },
    [externalMessagesMap]
  );

  // 全量来源元信息 + 各自真实 count + 本地/网页会话组装
  const allSourceRows = React.useMemo(() => {
    const edenSeedRecords = Object.values(seedState).filter(
      (item) => item?.captureKey === EDEN_ROOM_CAPTURE_KEY
    );
    const cliAgentIds = new Set(cliAgents.map((a) => a.id));

    // 将全局 feed 与按源分页的数据都按 source 归桶（去重）
    const extItemsBySource = new Map();
    const pushExt = (raw) => {
      if (!raw?.source || !raw?.convId) return;
      let bucket = extItemsBySource.get(raw.source);
      if (!bucket) {
        bucket = new Map();
        extItemsBySource.set(raw.source, bucket);
      }
      if (!bucket.has(raw.convId)) {
        bucket.set(raw.convId, mapExternalRaw(raw));
      }
    };
    for (const raw of externalFeedState.items) pushExt(raw);
    for (const page of Object.values(externalPagesBySource)) {
      for (const raw of page?.items || []) pushExt(raw);
    }

    const mergedExternalByAgentId = new Map();
    const standaloneExternalSources = [];
    for (const src of externalSources) {
      if (!src?.source) continue;
      const mergeIds = Array.isArray(src.mergeAgentIds) ? src.mergeAgentIds : [];
      const targetAgentId = mergeIds.find((id) => cliAgentIds.has(id));
      const loadedMap = extItemsBySource.get(src.source);
      const loadedConvs = loadedMap ? Array.from(loadedMap.values()) : [];
      if (targetAgentId) {
        const bucket = mergedExternalByAgentId.get(targetAgentId) || {
          sources: [],
          captureKeys: [],
          conversations: [],
          totalExternalCount: 0,
          latestUpdatedAt: null,
        };
        bucket.sources.push(src.source);
        if (src.captureKey) bucket.captureKeys.push(src.captureKey);
        bucket.conversations.push(...loadedConvs);
        bucket.totalExternalCount += Number(src.totalCount || loadedConvs.length);
        if (src.updatedAt) {
          const curT = bucket.latestUpdatedAt ? new Date(bucket.latestUpdatedAt).getTime() : 0;
          const nextT = new Date(src.updatedAt).getTime() || 0;
          if (nextT > curT) bucket.latestUpdatedAt = src.updatedAt;
        }
        mergedExternalByAgentId.set(targetAgentId, bucket);
      } else {
        standaloneExternalSources.push(src);
      }
    }

    const agentRows = allAgents.map((agent) => {
      const isWeb = isWebAgent(agent);
      if (isWeb) {
        const conversations = sourceData[agent.id] || [];
        return {
          agent,
          isWeb: true,
          isGroup: false,
          isExternal: false,
          externalSources: [],
          externalCaptureKeys: [],
          kind: "web",
          authorized: !disabledIds.includes(agent.id),
          conversations,
          count: conversations.length,
          updatedAt: latestConversationTime(conversations),
        };
      }

      const agentSessions = (sessions || []).filter(
        (s) => (s.type === "direct" && s.agentId === agent.id) || s.id === agent.id
      );

      const validSessions = agentSessions.filter((s) => {
        const sMsgs = storeMessages?.get(s.id);
        const hasStoreMsgs = Array.isArray(sMsgs) && sMsgs.length > 0;
        const hasLocalMsgs = Array.isArray(nativeMessagesMap[s.id]) && nativeMessagesMap[s.id].length > 0;
        const hasLastMessage = Boolean(s.lastMessage?.content && String(s.lastMessage.content).trim());
        const hasSeedRec = Boolean(seedState[seedLookupKey(EDEN_ROOM_CAPTURE_KEY, s.id)]);
        return hasStoreMsgs || hasLocalMsgs || hasLastMessage || hasSeedRec;
      });
      const displaySessions = validSessions.length > 0 ? validSessions : agentSessions;

      const convMap = new Map();
      for (const s of displaySessions) {
        const seedRec = seedState[seedLookupKey(EDEN_ROOM_CAPTURE_KEY, s.id)];
        convMap.set(s.id, buildSessionConversation(s, seedRec, "本地对话"));
      }
      for (const rec of edenSeedRecords) {
        if (rec?.metadata?.agentId === agent.id && !convMap.has(rec.conversationId)) {
          convMap.set(rec.conversationId, buildSessionConversation(null, rec, "本地对话"));
        }
      }

      const nativeCount = convMap.size;
      const mergedExt = mergedExternalByAgentId.get(agent.id);
      const externalCaptureKeys = mergedExt ? mergedExt.captureKeys : [];
      const extSourceIds = mergedExt ? mergedExt.sources : [];
      if (mergedExt) {
        for (const extConv of mergedExt.conversations) {
          const mapKey = `${extConv.captureKey}:${extConv.convId}`;
          if (!convMap.has(mapKey)) {
            convMap.set(mapKey, extConv);
          }
        }
      }

      const conversations = Array.from(convMap.values()).sort((a, b) => {
        const tA = new Date(a.updatedAt).getTime() || 0;
        const tB = new Date(b.updatedAt).getTime() || 0;
        return tB - tA;
      });

      const nativeConvIds = conversations.filter((c) => !c.isExternal).map((c) => c.convId);
      const roomKeys = [agent.id, ...externalCaptureKeys, ...nativeConvIds];
      const authorized = !roomKeys.some((k) => excludedRoomIds.includes(k));
      const latestNative = latestConversationTime(conversations);
      const latestAt =
        mergedExt?.latestUpdatedAt &&
        (!latestNative || new Date(mergedExt.latestUpdatedAt).getTime() > new Date(latestNative).getTime())
          ? mergedExt.latestUpdatedAt
          : latestNative;

      return {
        agent,
        isWeb: false,
        isGroup: false,
        isExternal: false,
        hasMergedExternal: externalCaptureKeys.length > 0,
        externalSources: extSourceIds,
        externalCaptureKeys,
        kind: "cli",
        authorized,
        conversations,
        count: nativeCount + Number(mergedExt?.totalExternalCount || 0),
        updatedAt: latestAt,
      };
    });

    const standaloneExternalRows = standaloneExternalSources.map((src) => {
      const loadedMap = extItemsBySource.get(src.source);
      const conversations = loadedMap
        ? Array.from(loadedMap.values()).sort((a, b) => {
            const tA = new Date(a.updatedAt).getTime() || 0;
            const tB = new Date(b.updatedAt).getTime() || 0;
            return tB - tA;
          })
        : [];
      const capKey = src.captureKey || `${EXTERNAL_CAPTURE_PREFIX}${src.source}`;
      const authorized = !excludedRoomIds.includes(capKey) && !excludedRoomIds.includes(src.source);
      return {
        agent: {
          id: capKey,
          name: src.label || src.source,
          type: "external",
          externalSource: src.source,
        },
        isWeb: false,
        isGroup: false,
        isExternal: true,
        externalSources: [src.source],
        externalCaptureKeys: [capKey],
        kind: "cli",
        authorized,
        conversations,
        count: Number(src.totalCount || conversations.length),
        updatedAt: src.updatedAt || latestConversationTime(conversations),
      };
    });

    const groupConvMap = new Map();
    const directIds = new Set(
      (sessions || [])
        .filter((s) => s.type === "direct")
        .map((s) => s.id)
    );
    for (const s of (sessions || []).filter((item) => item.type === "group")) {
      const seedRec = seedState[seedLookupKey(EDEN_ROOM_CAPTURE_KEY, s.id)];
      groupConvMap.set(s.id, buildSessionConversation(s, seedRec, "群聊"));
    }
    for (const rec of edenSeedRecords) {
      const isDirect = rec?.metadata?.roomType === "direct" || directIds.has(rec.conversationId);
      if (!isDirect && !groupConvMap.has(rec.conversationId)) {
        groupConvMap.set(rec.conversationId, buildSessionConversation(null, rec, "群聊"));
      }
    }
    const groupConversations = Array.from(groupConvMap.values()).sort((a, b) => {
      const tA = new Date(a.updatedAt).getTime() || 0;
      const tB = new Date(b.updatedAt).getTime() || 0;
      return tB - tA;
    });
    const groupRow = {
      agent: { id: GROUP_SOURCE_ID, name: "群聊", type: "group" },
      isWeb: false,
      isGroup: true,
      isExternal: false,
      externalSources: [],
      externalCaptureKeys: [],
      kind: "group",
      authorized: ![GROUP_SOURCE_ID, ...groupConversations.map((c) => c.convId)].some((k) =>
        excludedRoomIds.includes(k)
      ),
      conversations: groupConversations,
      count: groupConversations.length,
      updatedAt: latestConversationTime(groupConversations),
    };

    const combined = [groupRow, ...standaloneExternalRows, ...agentRows];
    return combined.sort((a, b) => {
      if ((b.count > 0) !== (a.count > 0)) return b.count > 0 ? 1 : -1;
      const tA = new Date(a.updatedAt || 0).getTime() || 0;
      const tB = new Date(b.updatedAt || 0).getTime() || 0;
      return tB - tA;
    });
  }, [
    allAgents,
    cliAgents,
    disabledIds,
    buildSessionConversation,
    excludedRoomIds,
    externalFeedState.items,
    externalPagesBySource,
    externalSources,
    mapExternalRaw,
    nativeMessagesMap,
    seedState,
    sessions,
    sourceData,
    storeMessages,
  ]);

  const selectedSourceRow = React.useMemo(
    () => (selectedAgentId === "all" ? null : allSourceRows.find((r) => r.agent.id === selectedAgentId) || null),
    [allSourceRows, selectedAgentId]
  );

  // 选中某个带外部来源的 AI 时，按需加载它的专属首页（确保 Cursor / DeepSeek / Hermes 等任意来源都能立刻展示）
  React.useEffect(() => {
    if (!selectedSourceRow || !selectedSourceRow.externalSources?.length) return;
    for (const sid of selectedSourceRow.externalSources) {
      if (!externalPagesBySource[sid]) {
        fetchExternalSourcePage(sid, { offset: 0, append: false });
      }
    }
  }, [selectedSourceRow, externalPagesBySource, fetchExternalSourcePage]);

  // 搜索词或选中 AI 变化时，向后端发起全库外部对话搜索
  const activeSearchExternalSourceKey = React.useMemo(() => {
    if (selectedSourceRow) {
      return (selectedSourceRow.externalSources || []).join(",");
    }
    return "";
  }, [selectedSourceRow]);

  React.useEffect(() => {
    const q = submittedQuery.trim();
    if (!q) {
      setExternalSearchState({
        query: "",
        sourceKey: "",
        items: [],
        total: 0,
        hasMore: false,
        sourceCounts: {},
        loading: false,
      });
      return;
    }
    // 选了纯网页 AI 或群聊时无需搜外部客户端
    if (selectedSourceRow && selectedSourceRow.externalSources.length === 0) {
      setExternalSearchState({
        query: q,
        sourceKey: "",
        items: [],
        total: 0,
        hasMore: false,
        sourceCounts: {},
        loading: false,
      });
      return;
    }
    fetchExternalSearchPage(q, {
      sourceKey: activeSearchExternalSourceKey,
      offset: 0,
      append: false,
    });
  }, [submittedQuery, activeSearchExternalSourceKey, selectedSourceRow, fetchExternalSearchPage]);

  // 建立 externalSource -> row 映射，用于把后端搜索命中的外部对话挂回对应的来源展示
  const rowByExternalSource = React.useMemo(() => {
    const map = new Map();
    for (const row of allSourceRows) {
      for (const sid of row.externalSources || []) {
        map.set(sid, row);
      }
    }
    return map;
  }, [allSourceRows]);

  // 扁平化全源对话流（融合普通浏览与后端全库搜索结果）
  const allConversations = React.useMemo(() => {
    const q = submittedQuery.trim();
    const seen = new Set();
    const list = [];

    const addItem = (row, conv) => {
      const seedRec = seedRecordFor(row.agent, conv);
      const item = {
        ...conv,
        agent: row.agent,
        isWeb: row.isWeb,
        isGroup: row.isGroup,
        kind: row.kind,
        authorized: row.authorized,
        seedRecord: seedRec,
        seedTone: seedProgress(seedRec)?.tone || null,
      };
      item.uniqueKey = conversationUniqueKey(item);
      if (seen.has(item.uniqueKey)) return;
      seen.add(item.uniqueKey);
      list.push(item);
    };

    if (q) {
      // 1. 本地 / 网页 / 群聊（非外部）前端精确检索
      for (const row of allSourceRows) {
        for (const conv of row.conversations) {
          if (!conv.isExternal && matchConversation({ ...conv, agent: row.agent }, q)) {
            addItem(row, conv);
          }
        }
      }
      // 2. 后端全库命中的外部对话
      for (const raw of externalSearchState.items) {
        const row = rowByExternalSource.get(raw.source) || {
          agent: {
            id: raw.captureKey || `${EXTERNAL_CAPTURE_PREFIX}${raw.source}`,
            name: raw.sourceLabel || raw.source,
            type: "external",
            externalSource: raw.source,
          },
          isWeb: false,
          isGroup: false,
          kind: "cli",
          authorized: true,
        };
        addItem(row, mapExternalRaw(raw));
      }
    } else {
      for (const row of allSourceRows) {
        for (const conv of row.conversations) {
          addItem(row, conv);
        }
      }
    }

    list.sort((a, b) => {
      const tA = new Date(a.updatedAt).getTime() || 0;
      const tB = new Date(b.updatedAt).getTime() || 0;
      return tB - tA;
    });
    return list;
  }, [
    allSourceRows,
    externalSearchState.items,
    mapExternalRaw,
    rowByExternalSource,
    seedRecordFor,
    submittedQuery,
  ]);

  // 多维筛选后的对话列表
  const filteredConversations = React.useMemo(() => {
    const minTimestamp = getMinTimestampForRange(timeRange);

    return allConversations.filter((item) => {
      if (sourceKind !== "all" && item.kind !== sourceKind) return false;
      if (selectedAgentId !== "all" && item.agent?.id !== selectedAgentId) return false;
      if (minTimestamp !== null) {
        const ts = new Date(item.updatedAt).getTime();
        if (!Number.isFinite(ts) || ts < minTimestamp) return false;
      }
      if (statusFilter !== "all" && item.seedTone !== statusFilter) return false;
      return true;
    });
  }, [allConversations, sourceKind, selectedAgentId, timeRange, statusFilter]);

  React.useEffect(() => {
    setVisibleConvLimit(60);
  }, [sourceKind, selectedAgentId, timeRange, statusFilter, submittedQuery]);

  // 判断后端是否还有更多可加载的外部对话
  const remoteHasMore = React.useMemo(() => {
    const q = submittedQuery.trim();
    if (q) return externalSearchState.hasMore;
    if (sourceKind === "web" || sourceKind === "group") return false;
    if (selectedSourceRow) {
      return (selectedSourceRow.externalSources || []).some(
        (sid) => externalPagesBySource[sid]?.hasMore
      );
    }
    return externalFeedState.hasMore;
  }, [
    submittedQuery,
    externalSearchState.hasMore,
    sourceKind,
    selectedSourceRow,
    externalPagesBySource,
    externalFeedState.hasMore,
  ]);

  const remoteLoadingMore = React.useMemo(() => {
    const q = submittedQuery.trim();
    if (q) return externalSearchState.loading;
    if (selectedSourceRow) {
      return (selectedSourceRow.externalSources || []).some(
        (sid) => externalPagesBySource[sid]?.loading
      );
    }
    return externalFeedState.loading;
  }, [
    submittedQuery,
    externalSearchState.loading,
    selectedSourceRow,
    externalPagesBySource,
    externalFeedState.loading,
  ]);

  const handleLoadMore = React.useCallback(() => {
    setVisibleConvLimit((n) => n + EXTERNAL_PAGE_SIZE);
    const q = submittedQuery.trim();
    if (q) {
      if (externalSearchState.hasMore && !externalSearchState.loading) {
        fetchExternalSearchPage(q, {
          sourceKey: activeSearchExternalSourceKey,
          offset: externalSearchState.items.length,
          append: true,
        });
      }
      return;
    }
    if (selectedSourceRow && selectedSourceRow.externalSources?.length) {
      for (const sid of selectedSourceRow.externalSources) {
        const st = externalPagesBySource[sid];
        if (st?.hasMore && !st.loading) {
          fetchExternalSourcePage(sid, { offset: st.items.length, append: true });
        }
      }
      return;
    }
    if (externalFeedState.hasMore && !externalFeedState.loading) {
      fetchExternalFeedPage({ offset: externalFeedState.items.length, append: true });
    }
  }, [
    submittedQuery,
    externalSearchState,
    activeSearchExternalSourceKey,
    fetchExternalSearchPage,
    selectedSourceRow,
    externalPagesBySource,
    fetchExternalSourcePage,
    externalFeedState,
    fetchExternalFeedPage,
  ]);

  // Tree 里「来源」链接指回这里（/seed?conversation=<pk>）
  const [searchParams, setSearchParams] = useSearchParams();
  const conversationParam = searchParams.get("conversation");
  React.useEffect(() => {
    if (!conversationParam || !Object.keys(seedState).length || allConversations.length === 0) return;
    const record = Object.values(seedState).find((item) => item.id === conversationParam);
    if (!record) return;
    const matched = allConversations.find((item) => {
      if (item.convId !== record.conversationId) return false;
      if (record.captureKey === EDEN_ROOM_CAPTURE_KEY) return !item.isWeb && !item.isExternal;
      if (String(record.captureKey || "").startsWith(EXTERNAL_CAPTURE_PREFIX)) {
        return item.captureKey === record.captureKey;
      }
      return item.isWeb && captureKeyForAgent(item.agent?.id) === record.captureKey;
    });
    if (matched) {
      setActiveConvKey(matched.uniqueKey);
      setDetailOpen(true);
      const next = new URLSearchParams(searchParams);
      next.delete("conversation");
      setSearchParams(next, { replace: true });
    }
  }, [conversationParam, seedState, allConversations, searchParams, setSearchParams]);

  const selectedConversation = React.useMemo(() => {
    if (!activeConvKey) return null;
    return (
      filteredConversations.find((c) => c.uniqueKey === activeConvKey) ||
      allConversations.find((c) => c.uniqueKey === activeConvKey) ||
      null
    );
  }, [activeConvKey, filteredConversations, allConversations]);

  const activeConvIndex = React.useMemo(() => {
    if (!activeConvKey) return -1;
    return filteredConversations.findIndex((c) => c.uniqueKey === activeConvKey);
  }, [activeConvKey, filteredConversations]);

  // 批量预热本地会话消息，确保全局搜索覆盖多轮内容
  React.useEffect(() => {
    if (!sessions || sessions.length === 0) return;
    const sessionIds = sessions.map((s) => s.id).filter(Boolean);
    if (sessionIds.length === 0) return;
    let cancelled = false;
    sessionHistoryDB
      .getMessagesForSessions(sessionIds, { limitPerSession: 300 })
      .then((grouped) => {
        if (cancelled) return;
        setNativeMessagesMap((prev) => {
          let changed = false;
          const next = { ...prev };
          for (const [sid, msgs] of Object.entries(grouped)) {
            if (Array.isArray(msgs) && msgs.length > 0 && (!next[sid] || next[sid].length < msgs.length)) {
              next[sid] = msgs.map((m) => ({
                id: m.id,
                role: m.sender === "user" || m.isUser ? "user" : "assistant",
                content: m.content || "",
                timestamp: m.timestamp || m.createdAt,
                toolCalls: m.toolCalls,
                toolResults: m.toolResults,
                reasoning: m.reasoning,
              }));
              changed = true;
            }
          }
          return changed ? next : prev;
        });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [sessions]);

  // 详情弹窗打开时，按需加载选中本地会话完整历史
  React.useEffect(() => {
    if (!detailOpen || !selectedConversation?.isNativeSession || !selectedConversation?.convId) return;
    const convId = selectedConversation.convId;
    try {
      wsClient.getMessageHistory(convId);
    } catch {}
    if (!nativeMessagesMap[convId]) {
      let cancelled = false;
      sessionHistoryDB
        .getMessages(convId, { limit: 300 })
        .then((msgs) => {
          if (cancelled || !Array.isArray(msgs) || msgs.length === 0) return;
          const mapped = msgs.map((m) => ({
            id: m.id,
            role: m.sender === "user" || m.isUser ? "user" : "assistant",
            content: m.content || "",
            timestamp: m.timestamp || m.createdAt,
            toolCalls: m.toolCalls,
            toolResults: m.toolResults,
            reasoning: m.reasoning,
          }));
          setNativeMessagesMap((prev) => ({ ...prev, [convId]: mapped }));
        })
        .catch(() => {});
      return () => {
        cancelled = true;
      };
    }
  }, [detailOpen, selectedConversation?.convId, selectedConversation?.isNativeSession, nativeMessagesMap]);

  // 详情弹窗打开时，按需加载外部客户端对话完整历史
  React.useEffect(() => {
    if (
      !detailOpen ||
      !selectedConversation?.isExternal ||
      !selectedConversation?.externalSource ||
      !selectedConversation?.convId
    ) {
      return;
    }
    const cacheKey = externalMessageCacheKey(selectedConversation.externalSource, selectedConversation.convId);
    if (Array.isArray(externalMessagesMap[cacheKey]) && externalMessagesMap[cacheKey].length > 0) {
      return;
    }
    let cancelled = false;
    setExternalDetailLoadingKey(cacheKey);
    fetch(
      `/api/seed/external/conversations/${encodeURIComponent(selectedConversation.externalSource)}/${encodeURIComponent(selectedConversation.convId)}`
    )
      .then((res) => res.json())
      .then((data) => {
        if (cancelled || !data?.success || !Array.isArray(data.messages)) return;
        setExternalMessagesMap((prev) => ({ ...prev, [cacheKey]: data.messages }));
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) {
          setExternalDetailLoadingKey((cur) => (cur === cacheKey ? null : cur));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [detailOpen, selectedConversation, externalMessagesMap]);

  const activeConversationWithDetails = React.useMemo(() => {
    if (!selectedConversation) return null;
    if (selectedConversation.isExternal) {
      const cacheKey = externalMessageCacheKey(selectedConversation.externalSource, selectedConversation.convId);
      const cachedExt = externalMessagesMap[cacheKey];
      if (Array.isArray(cachedExt) && cachedExt.length > 0) {
        return { ...selectedConversation, messages: cachedExt };
      }
      return selectedConversation;
    }
    if (selectedConversation.isNativeSession) {
      const sMsgs = storeMessages?.get(selectedConversation.convId);
      if (Array.isArray(sMsgs) && sMsgs.length > 0) {
        return {
          ...selectedConversation,
          messages: sMsgs.map((m) => ({
            id: m.id,
            role: m.sender === "user" || m.isUser ? "user" : "assistant",
            senderName: m.senderName || m.sender || "",
            content: m.content || "",
            timestamp: m.timestamp,
            toolCalls: m.toolCalls,
            toolResults: m.toolResults,
            reasoning: m.reasoning,
          })),
        };
      }
      if (
        Array.isArray(nativeMessagesMap[selectedConversation.convId]) &&
        nativeMessagesMap[selectedConversation.convId].length > 0
      ) {
        return {
          ...selectedConversation,
          messages: nativeMessagesMap[selectedConversation.convId],
        };
      }
    }
    return selectedConversation;
  }, [selectedConversation, storeMessages, nativeMessagesMap, externalMessagesMap]);

  // 补齐站内/群聊会话的后端 Seed 消息
  React.useEffect(() => {
    if (!detailOpen || !selectedConversation?.isNativeSession || !selectedConversation?.convId) return;
    const convId = selectedConversation.convId;
    const seedRec = seedState[seedLookupKey(EDEN_ROOM_CAPTURE_KEY, convId)];
    if (!seedRec?.id) return;
    const existingCount = activeConversationWithDetails?.messages?.length || 0;
    if (existingCount >= (seedRec.messageCount || 0) && existingCount > 0) return;

    let cancelled = false;
    fetch(`/api/seed/conversations/${encodeURIComponent(seedRec.id)}`)
      .then((res) => res.json())
      .then((data) => {
        if (cancelled || !data?.success || !Array.isArray(data.messages) || data.messages.length === 0) return;
        const mapped = data.messages.map((m) => ({
          id: m.metadata?.source_message_id || m.messageKey,
          role: m.role,
          senderName: m.metadata?.sender_name || m.metadata?.sender_id || "",
          content: m.content || "",
          timestamp: m.metadata?.timestamp || m.createdAt,
        }));
        setNativeMessagesMap((prev) => {
          const prevLen = Array.isArray(prev[convId]) ? prev[convId].length : 0;
          if (mapped.length <= prevLen) return prev;
          return { ...prev, [convId]: mapped };
        });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [detailOpen, selectedConversation, seedState, activeConversationWithDetails?.messages?.length]);

  const handleSourceAuthorizedChange = React.useCallback(
    async (row, value) => {
      if (!row) return;
      if (row.isWeb) {
        setAuthorized(row.agent.id, value);
        return;
      }
      const targetIds = new Set([
        row.isGroup ? GROUP_SOURCE_ID : row.agent.id,
        ...(row.externalCaptureKeys || []),
        ...(row.conversations || [])
          .filter((c) => !c.isExternal)
          .map((c) => c.convId)
          .filter(Boolean),
      ]);
      if (row.agent?.externalSource) {
        targetIds.add(row.agent.externalSource);
      }
      const nextExcluded = value
        ? excludedRoomIds.filter((id) => !targetIds.has(id))
        : Array.from(new Set([...excludedRoomIds, ...targetIds]));
      setExcludedRoomIds(nextExcluded);
      try {
        await fetch("/api/tree/auto-distill/config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ excluded_room_ids: nextExcluded }),
        });
      } catch {}
    },
    [excludedRoomIds, setAuthorized]
  );

  const clearRecords = async (agent) => {
    if (!agent) return;
    if (agent.type === "external") {
      window.alert(`${agent.name} 的本地记录为只读扫描，不会删除原客户端历史。`);
      return;
    }
    if (isWebAgent(agent)) {
      const confirmed = window.confirm(`确定清空 ${agent.name} 已采集的网页对话记录吗？`);
      if (!confirmed) return;
      await capApi()?.clear?.(captureKeyForAgent(agent.id));
      setSourceData((current) => ({ ...current, [agent.id]: [] }));
      refreshCollections();
    } else {
      const confirmed = window.confirm(
        `确定清空与 ${agent.name} 的会话记录吗？（原客户端本地历史文件不会被删除）`
      );
      if (!confirmed) return;
      const agentSessions = (sessions || []).filter((s) =>
        agent.id === GROUP_SOURCE_ID
          ? s.type === "group"
          : (s.type === "direct" && s.agentId === agent.id) || s.id === agent.id
      );
      for (const s of agentSessions) {
        await sessionHistoryDB.clearHistory(s.id).catch(() => {});
        useEdenStore.getState().deleteSession?.(s.id);
      }
      setNativeMessagesMap({});
    }
  };

  const hasActiveFilters =
    sourceKind !== "all" ||
    selectedAgentId !== "all" ||
    timeRange !== "all" ||
    statusFilter !== "all" ||
    Boolean(submittedQuery.trim());

  const resetAllFilters = () => {
    setSourceKind("all");
    setSelectedAgentId("all");
    setTimeRange("all");
    setStatusFilter("all");
    setQuery("");
    setSubmittedQuery("");
  };

  // 真实总对话数（来自各来源 totalCount 汇总）
  const totalConversations = React.useMemo(
    () => allSourceRows.reduce((sum, row) => sum + (row.count || 0), 0),
    [allSourceRows]
  );
  const authorizedSourcesCount = allSourceRows.filter((r) => r.authorized).length;
  const activeTimeLabel = TIME_RANGE_OPTIONS.find((t) => t.key === timeRange)?.label || "全部时间";
  const activeStatusLabel = STATUS_FILTER_OPTIONS.find((s) => s.key === statusFilter)?.label || "全部状态";

  const showLoadMore = filteredConversations.length > visibleConvLimit || remoteHasMore;

  return (
    <div className="h-full w-full flex flex-col bg-background overflow-hidden">
      {/* 移动端固定顶栏 */}
      <MobilePageHeader
        title="Seed"
        onBack={() => navigate("/mine")}
        backLabel="返回"
        className="fixed inset-x-0 top-0 z-[80] h-12 px-3 lg:hidden"
        titleClassName="text-[18px]"
        right={
          <div className="flex items-center gap-1">
            <Button
              variant="ghost"
              size="icon"
              onClick={() => {
                refreshExternalHistories(true);
                refreshSeedState();
              }}
              disabled={externalLoading}
              className="h-8 w-8 rounded-lg text-muted-foreground"
              aria-label="重新扫描"
            >
              <RefreshCw size={15} className={externalLoading ? "animate-spin" : ""} />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              onClick={() => setCaptureSettingsOpen(true)}
              className="h-8 w-8 rounded-lg text-muted-foreground"
              aria-label="采集与来源管理"
            >
              <SlidersHorizontal size={15} />
            </Button>
          </div>
        }
      />
      <div className="h-12 shrink-0 lg:hidden" aria-hidden="true" />

      {/* 桌面端顶栏：紧凑合并标题、隐私标识与全局采集控制 */}
      <MobilePageHeader
        title="Seed"
        onBack={() => navigate("/mine")}
        className="hidden h-14 shrink-0 px-4 lg:flex"
        right={
          <div className="flex items-center gap-2.5">
            <span
              className="hidden xl:inline-flex items-center gap-1.5 rounded-full bg-muted/40 px-2.5 py-1 text-[11px] text-muted-foreground"
              title="采集内容仅保存在本机；开启 Tree 沉淀后，被沉淀的内容会发送给你配置的模型服务"
            >
              <ShieldCheck size={12} className="text-primary shrink-0" />
              仅存本机 · {allSourceRows.length} 个来源 · {totalConversations} 条对话
            </span>
            {!nativeAvailable && (
              <span className="hidden xl:inline-flex items-center gap-1 text-xs text-destructive">
                <AlertTriangle size={12} /> 需桌面端
              </span>
            )}
            <Button
              variant="ghost"
              size="icon"
              onClick={() => {
                refreshExternalHistories(true);
                refreshSeedState();
              }}
              disabled={externalLoading}
              className="h-8 w-8 rounded-lg text-muted-foreground hover:text-foreground"
              title="重新扫描本机对话"
              aria-label="重新扫描本机对话"
            >
              <RefreshCw size={14} className={externalLoading ? "animate-spin" : ""} />
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setCaptureSettingsOpen(true)}
              className="h-8 gap-1.5 rounded-lg border-border/60 bg-card/60 px-2.5 text-xs font-medium text-foreground/90 hover:bg-muted/50"
            >
              <SlidersHorizontal size={13} className="text-muted-foreground" />
              <span>来源管理</span>
              <span className="rounded bg-muted/80 px-1 py-0.2 text-[10px] text-muted-foreground">
                {authorizedSourcesCount}/{allSourceRows.length}
              </span>
            </Button>
            <div className="h-4 w-px bg-border/60" aria-hidden="true" />
            <label
              className="flex cursor-pointer items-center gap-2 text-xs font-medium text-foreground/85 select-none"
              title="开启或暂停网页 AI 对话自动采集"
            >
              <span className="text-muted-foreground">{enabled ? "网页采集" : "采集暂停"}</span>
              <Switch checked={enabled} onCheckedChange={setEnabled} className="scale-[0.88]" aria-label="网页采集总开关" />
            </label>
          </div>
        }
      />

      {/* 主体内容区：顶部筛选条 + 下方小卡片网格 */}
      <div className="min-h-0 flex-1 flex flex-col overflow-hidden">
        <div className="mx-auto flex h-full w-full max-w-[1680px] min-h-0 flex-col px-3 pb-3 pt-3 lg:px-5 lg:pb-5 lg:pt-3.5">
          {/* 顶部统一筛选工具栏 */}
          <div className="shrink-0 rounded-xl border border-border/50 bg-card/70 p-2.5 backdrop-blur-sm">
            <div className="flex flex-wrap items-center gap-2">
              {/* 搜索框 */}
              <div className="relative flex min-w-[200px] flex-1 items-center sm:max-w-sm lg:max-w-md">
                <Search size={14} className="pointer-events-none absolute left-3 text-muted-foreground" />
                <input
                  type="text"
                  value={query}
                  onCompositionStart={() => {
                    isComposingRef.current = true;
                  }}
                  onCompositionEnd={(e) => {
                    isComposingRef.current = false;
                    const val = e.target.value;
                    setQuery(val);
                    setSubmittedQuery(val.trim());
                  }}
                  onChange={(e) => {
                    const val = e.target.value;
                    setQuery(val);
                    if (!val.trim()) setSubmittedQuery("");
                  }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      if (isComposingRef.current) return;
                      e.preventDefault();
                      setSubmittedQuery(query.trim());
                    } else if (e.key === "Escape") {
                      setQuery("");
                      setSubmittedQuery("");
                    }
                  }}
                  placeholder="搜索对话标题、内容或关键词..."
                  className="h-9 w-full rounded-lg border border-border/60 bg-background/70 pl-9 pr-8 text-xs text-foreground placeholder:text-muted-foreground/70 transition-all focus:border-primary/50 focus:bg-background focus:outline-none focus:ring-1 focus:ring-primary/30"
                />
                {query && (
                  <button
                    type="button"
                    onClick={() => {
                      setQuery("");
                      setSubmittedQuery("");
                    }}
                    className="absolute right-2 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                    aria-label="清空搜索"
                  >
                    <X size={13} />
                  </button>
                )}
              </div>

              {/* 筛选控件组 */}
              <div className="flex flex-wrap items-center gap-2">
                {/* 1. AI 来源筛选（独立 Popover，搜索框不丢焦点） */}
                <SourceFilterPopover
                  rows={allSourceRows}
                  selectedAgentId={selectedAgentId}
                  selectedRow={selectedSourceRow}
                  sourceKind={sourceKind}
                  onSelectAgent={(id) => {
                    setSelectedAgentId(id);
                    if (id !== "all") setSourceKind("all");
                  }}
                  onSelectKind={(kind) => {
                    setSourceKind(kind);
                    setSelectedAgentId("all");
                  }}
                />

                {/* 2. 时间范围筛选 */}
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <button
                      type="button"
                      className={`inline-flex h-9 items-center gap-1.5 rounded-lg border px-3 text-xs font-medium transition-colors focus:outline-none ${
                        timeRange !== "all"
                          ? "border-primary/45 bg-primary/10 text-primary"
                          : "border-border/60 bg-background/70 text-foreground/85 hover:bg-muted/50"
                      }`}
                    >
                      <Calendar size={13} className={timeRange !== "all" ? "text-primary" : "text-muted-foreground"} />
                      <span>{activeTimeLabel}</span>
                      <ChevronDown size={13} className="opacity-60" />
                    </button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="start" className="w-40 p-1">
                    {TIME_RANGE_OPTIONS.map((opt) => (
                      <DropdownMenuItem
                        key={opt.key}
                        onClick={() => setTimeRange(opt.key)}
                        className="flex cursor-pointer items-center justify-between rounded-md px-2.5 py-1.5 text-xs"
                      >
                        <span>{opt.label}</span>
                        {timeRange === opt.key && <Check size={13} className="text-primary" />}
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>

                {/* 3. 沉淀状态筛选 */}
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <button
                      type="button"
                      className={`inline-flex h-9 items-center gap-1.5 rounded-lg border px-3 text-xs font-medium transition-colors focus:outline-none ${
                        statusFilter !== "all"
                          ? "border-primary/45 bg-primary/10 text-primary"
                          : "border-border/60 bg-background/70 text-foreground/85 hover:bg-muted/50"
                      }`}
                    >
                      <Sparkles size={13} className={statusFilter !== "all" ? "text-primary" : "text-muted-foreground"} />
                      <span>{activeStatusLabel}</span>
                      <ChevronDown size={13} className="opacity-60" />
                    </button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="start" className="w-40 p-1">
                    {STATUS_FILTER_OPTIONS.map((opt) => (
                      <DropdownMenuItem
                        key={opt.key}
                        onClick={() => setStatusFilter(opt.key)}
                        className="flex cursor-pointer items-center justify-between rounded-md px-2.5 py-1.5 text-xs"
                      >
                        <span>{opt.label}</span>
                        {statusFilter === opt.key && <Check size={13} className="text-primary" />}
                      </DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>

                {/* 重置筛选 */}
                {hasActiveFilters && (
                  <button
                    type="button"
                    onClick={resetAllFilters}
                    className="inline-flex h-9 items-center gap-1 rounded-lg px-2.5 text-xs text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground"
                    title="重置所有筛选条件"
                  >
                    <RotateCcw size={12} />
                    <span>重置</span>
                  </button>
                )}
              </div>

              {/* 右侧实时结果计数 */}
              <div className="ml-auto hidden items-center gap-2 text-xs text-muted-foreground md:flex">
                {remoteLoadingMore && <Loader2 size={12} className="animate-spin text-primary" />}
                <span>
                  {submittedQuery.trim()
                    ? `命中 ${Math.max(filteredConversations.length, externalSearchState.total)} 条`
                    : selectedSourceRow
                      ? `${selectedSourceRow.agent.name} · ${selectedSourceRow.count} 条`
                      : hasActiveFilters
                        ? `当前显示 ${filteredConversations.length} 条`
                        : `共 ${totalConversations} 条对话`}
                </span>
              </div>
            </div>
          </div>

          {/* 下方：响应式多列小卡片网格 */}
          <div className="mt-3 min-h-0 flex-1 overflow-y-auto pr-0.5 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-muted-foreground/20">
            {filteredConversations.length === 0 ? (
              remoteLoadingMore ? (
                <div className="flex min-h-[280px] items-center justify-center gap-2 text-sm text-muted-foreground">
                  <Loader2 size={16} className="animate-spin" />
                  <span>正在加载对话...</span>
                </div>
              ) : (
                <EmptyGridState
                  hasActiveFilters={hasActiveFilters}
                  searchQuery={submittedQuery.trim()}
                  selectedSourceRow={selectedSourceRow}
                  onReset={resetAllFilters}
                />
              )
            ) : (
              <>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
                  {filteredConversations.slice(0, visibleConvLimit).map((item) => (
                    <ConversationCard
                      key={item.uniqueKey}
                      item={item}
                      searchQuery={submittedQuery.trim()}
                      active={detailOpen && item.uniqueKey === activeConvKey}
                      onClick={() => {
                        setActiveConvKey(item.uniqueKey);
                        setDetailOpen(true);
                      }}
                    />
                  ))}
                </div>

                {showLoadMore && (
                  <div className="mt-4 flex justify-center pb-4">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={remoteLoadingMore}
                      className="h-9 gap-2 rounded-lg border-border/60 bg-card/70 px-6 text-xs text-muted-foreground hover:text-foreground"
                      onClick={handleLoadMore}
                    >
                      {remoteLoadingMore && <Loader2 size={13} className="animate-spin" />}
                      <span>
                        {remoteLoadingMore ? "加载中..." : "加载更多对话"}
                      </span>
                    </Button>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      </div>

      {/* 对话详情阅读弹窗 */}
      <ConversationDetailDialog
        open={detailOpen}
        onOpenChange={setDetailOpen}
        conversation={activeConversationWithDetails}
        loading={
          Boolean(
            selectedConversation?.isExternal &&
              externalDetailLoadingKey ===
                externalMessageCacheKey(selectedConversation.externalSource, selectedConversation.convId)
          )
        }
        seedRecord={selectedConversation?.seedRecord || null}
        seedResetting={seedResetting}
        onResetSeed={resetSeedCursor}
        hasPrev={activeConvIndex > 0}
        hasNext={activeConvIndex >= 0 && activeConvIndex < filteredConversations.length - 1}
        onPrev={() => {
          if (activeConvIndex > 0) {
            setActiveConvKey(filteredConversations[activeConvIndex - 1].uniqueKey);
          }
        }}
        onNext={() => {
          if (activeConvIndex >= 0 && activeConvIndex < filteredConversations.length - 1) {
            setActiveConvKey(filteredConversations[activeConvIndex + 1].uniqueKey);
          }
        }}
      />

      {/* 来源与采集设置管理弹窗 */}
      <CaptureSettingsDialog
        open={captureSettingsOpen}
        onOpenChange={setCaptureSettingsOpen}
        enabled={enabled}
        onEnabledChange={setEnabled}
        rows={allSourceRows}
        onAuthorizedChange={handleSourceAuthorizedChange}
        onClear={clearRecords}
        nativeAvailable={nativeAvailable}
      />
    </div>
  );
}

/* =========================== 顶部 AI 来源筛选 Popover =========================== */

function SourceFilterPopover({
  rows,
  selectedAgentId,
  selectedRow,
  sourceKind,
  onSelectAgent,
  onSelectKind,
}) {
  const [open, setOpen] = React.useState(false);
  const [searchText, setSearchText] = React.useState("");
  const [innerTab, setInnerTab] = React.useState("all");
  const containerRef = React.useRef(null);
  const inputRef = React.useRef(null);

  React.useEffect(() => {
    if (!open) return;
    const handlePointerDown = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (e) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  React.useEffect(() => {
    if (open) {
      setTimeout(() => inputRef.current?.focus(), 0);
    } else {
      setSearchText("");
    }
  }, [open]);

  const filteredRows = React.useMemo(() => {
    const q = searchText.trim().toLowerCase();
    return rows.filter((r) => {
      if (innerTab !== "all" && r.kind !== innerTab) return false;
      if (q && !String(r.agent?.name || "").toLowerCase().includes(q)) return false;
      return true;
    });
  }, [rows, innerTab, searchText]);

  const activeKindLabel = SOURCE_KIND_OPTIONS.find((k) => k.key === sourceKind)?.label;
  const isActive = selectedAgentId !== "all" || sourceKind !== "all";

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex h-9 max-w-[210px] items-center gap-1.5 rounded-lg border px-3 text-xs font-medium transition-colors focus:outline-none ${
          isActive
            ? "border-primary/45 bg-primary/10 text-primary"
            : "border-border/60 bg-background/70 text-foreground/85 hover:bg-muted/50"
        }`}
      >
        {selectedRow ? (
          <AgentAvatar agent={selectedRow.agent} size="xs" />
        ) : (
          <Filter size={13} className={isActive ? "text-primary" : "text-muted-foreground"} />
        )}
        <span className="truncate">
          {selectedRow
            ? selectedRow.agent.name
            : sourceKind !== "all"
              ? `全部${activeKindLabel}`
              : "全部 AI"}
        </span>
        <ChevronDown size={13} className={`shrink-0 opacity-60 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <div className="absolute left-0 top-[calc(100%+6px)] z-[60] w-72 overflow-hidden rounded-xl border border-border/70 bg-popover text-popover-foreground shadow-lg">
          {/* 分类快切 */}
          <div className="flex items-center gap-1 border-b border-border/40 bg-muted/25 p-1.5">
            {SOURCE_KIND_OPTIONS.map((tab) => (
              <button
                key={tab.key}
                type="button"
                onClick={() => setInnerTab(tab.key)}
                className={`flex-1 rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
                  innerTab === tab.key
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {/* 来源搜索 */}
          <div className="border-b border-border/40 p-2">
            <div className="relative flex items-center">
              <Search size={12} className="pointer-events-none absolute left-2.5 text-muted-foreground" />
              <input
                ref={inputRef}
                type="text"
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                placeholder="筛选 AI 名称..."
                className="h-7 w-full rounded-md border border-border/50 bg-background/80 pl-7 pr-6 text-xs text-foreground placeholder:text-muted-foreground/70 focus:border-primary/40 focus:outline-none"
              />
              {searchText && (
                <button
                  type="button"
                  onClick={() => setSearchText("")}
                  className="absolute right-1.5 text-muted-foreground hover:text-foreground"
                >
                  <X size={11} />
                </button>
              )}
            </div>
          </div>

          {/* 快捷全选当前分类 */}
          <div className="border-b border-border/35 p-1">
            <button
              type="button"
              onClick={() => {
                onSelectKind(innerTab);
                setOpen(false);
              }}
              className={`flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-xs transition-colors hover:bg-accent ${
                selectedAgentId === "all" && sourceKind === innerTab
                  ? "bg-primary/10 font-medium text-primary"
                  : "text-foreground"
              }`}
            >
              <span>
                {innerTab === "all"
                  ? "全部 AI 来源"
                  : `全部 ${SOURCE_KIND_OPTIONS.find((k) => k.key === innerTab)?.label}`}
              </span>
              {selectedAgentId === "all" && sourceKind === innerTab && <Check size={13} />}
            </button>
          </div>

          {/* 具体 AI 列表 */}
          <div className="max-h-64 overflow-y-auto p-1 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-muted-foreground/20">
            {filteredRows.length === 0 ? (
              <div className="py-6 text-center text-xs text-muted-foreground">没有匹配的 AI 来源</div>
            ) : (
              filteredRows.map((row) => {
                const selected = selectedAgentId === row.agent.id;
                return (
                  <button
                    key={row.agent.id}
                    type="button"
                    onClick={() => {
                      onSelectAgent(row.agent.id);
                      setOpen(false);
                    }}
                    className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs transition-colors hover:bg-accent ${
                      selected ? "bg-primary/10 font-medium text-primary" : "text-foreground"
                    }`}
                  >
                    <AgentAvatar agent={row.agent} size="xs" />
                    <span className="min-w-0 flex-1 truncate">{row.agent.name}</span>
                    <span className="shrink-0 text-[10px] text-muted-foreground">{row.count}</span>
                    {selected && <Check size={13} className="shrink-0 text-primary" />}
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}

/* =========================== 对话小卡片 =========================== */

function ConversationCard({ item, active, onClick, searchQuery = "" }) {
  const messages = Array.isArray(item?.messages) ? item.messages : [];
  const title = getConversationTitle(item);
  const matchedSnippet = searchQuery ? getMatchedSnippet(item, searchQuery) : null;
  const preview = matchedSnippet || getConversationPreview(item);
  const userCount = messages.filter((m) => isUserRole(m.role)).length;
  const aiCount = messages.filter((m) => !isUserRole(m.role)).length;

  return (
    <button
      type="button"
      onClick={onClick}
      className={`group flex flex-col justify-between rounded-xl border p-3.5 text-left transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/50 ${
        active
          ? "border-primary/50 bg-primary/[0.06] ring-1 ring-primary/30"
          : "border-border/50 bg-card/85 hover:border-border hover:bg-muted/25 hover:shadow-sm"
      }`}
    >
      <div>
        {/* 顶部行：AI 来源头像 + 名称 + 类型 + 沉淀状态 */}
        <div className="flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-1.5">
            <AgentAvatar agent={item.agent} size="xs" />
            <span className="truncate text-xs font-medium text-foreground/85">
              {item.agent?.name || "AI"}
            </span>
            <span
              className={`shrink-0 rounded px-1 py-0.2 text-[9px] font-medium leading-tight ${
                item.isWeb
                  ? "bg-sky-500/10 text-sky-600 dark:text-sky-400"
                  : item.isGroup
                    ? "bg-violet-500/10 text-violet-600 dark:text-violet-400"
                    : "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
              }`}
            >
              {item.isWeb ? "Web" : item.isGroup ? "群聊" : "本地"}
            </span>
          </div>
          <SeedProgressBadge seedRecord={item.seedRecord} />
        </div>

        {/* 标题 */}
        <h3 className="mt-2.5 line-clamp-1 text-[13.5px] font-semibold leading-snug text-foreground transition-colors group-hover:text-primary">
          <HighlightText text={title} highlight={searchQuery} />
        </h3>

        {/* 摘要预览（固定两行高度，保证同行卡片齐平） */}
        <p className="mt-1.5 line-clamp-2 min-h-[2.5rem] break-words text-xs leading-5 text-muted-foreground">
          <HighlightText text={preview} highlight={searchQuery} />
        </p>
      </div>

      {/* 底部元信息行 */}
      <div className="mt-3 flex items-center justify-between gap-2 border-t border-border/30 pt-2.5 text-[11px] text-muted-foreground/85">
        <span
          className="inline-flex min-w-0 items-center gap-1 truncate"
          title={formatDateTime(item?.updatedAt)}
        >
          <Clock3 size={11} className="shrink-0 opacity-75" />
          <span className="truncate">{formatCompactTime(item?.updatedAt)}</span>
        </span>
        <span className="inline-flex shrink-0 items-center gap-1 text-[11px] text-muted-foreground/75">
          {messages.length > 0 ? (
            <span>
              你 {userCount} · AI {aiCount}
            </span>
          ) : (
            <span className="inline-flex items-center gap-0.5 transition-colors group-hover:text-foreground">
              查看
              <ChevronRight size={11} className="transition-transform group-hover:translate-x-0.5" />
            </span>
          )}
        </span>
      </div>
    </button>
  );
}

/* =========================== 空状态 =========================== */

function EmptyGridState({ hasActiveFilters, searchQuery, selectedSourceRow, onReset }) {
  return (
    <div className="flex min-h-[320px] flex-col items-center justify-center rounded-xl border border-dashed border-border/50 bg-card/30 p-8 text-center">
      <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-muted/70 text-muted-foreground">
        {searchQuery ? <Search size={18} /> : <Eye size={18} />}
      </div>
      <div className="mt-3 text-sm font-semibold text-foreground">
        {searchQuery
          ? `未找到包含「${searchQuery}」的对话`
          : hasActiveFilters
            ? "当前筛选条件下暂无对话"
            : selectedSourceRow
              ? `${selectedSourceRow.agent.name} 暂无对话`
              : "还没有采集到任何对话"}
      </div>
      <p className="mt-1.5 max-w-sm text-xs leading-5 text-muted-foreground">
        {hasActiveFilters
          ? "可以切换其他 AI 来源、放宽时间范围或清除关键词再试。"
          : "在网页 AI、本地客户端或聊天室中进行对话后，记录会自动汇聚到这里。"}
      </p>
      {hasActiveFilters && (
        <Button variant="outline" size="sm" onClick={onReset} className="mt-4 h-8 gap-1.5 text-xs">
          <RotateCcw size={12} />
          清除筛选条件
        </Button>
      )}
    </div>
  );
}

/* =========================== 对话详情弹窗 =========================== */

function ConversationDetailDialog({
  open,
  onOpenChange,
  conversation,
  loading = false,
  seedRecord = null,
  seedResetting = false,
  onResetSeed,
  hasPrev,
  hasNext,
  onPrev,
  onNext,
}) {
  const agent = conversation?.agent || null;
  const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
  const title = conversation ? getConversationTitle(conversation) : "对话详情";
  const agentName = agent?.name || "AI";

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex h-[84vh] w-[calc(100vw-1.5rem)] max-w-3xl flex-col gap-0 overflow-hidden rounded-xl border-border/60 p-0">
        <DialogHeader className="shrink-0 border-b border-border/45 bg-card px-5 py-3.5 pr-12 text-left">
          <div className="flex items-start gap-3">
            <AgentAvatar agent={agent || { name: agentName }} size="md" />
            <div className="min-w-0 flex-1">
              <DialogTitle className="line-clamp-1 text-sm font-semibold leading-snug">
                {title}
              </DialogTitle>
              <DialogDescription className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                <span>{agentName}</span>
                <span>·</span>
                <span>{messages.length} 条消息</span>
                <span>·</span>
                <span>{formatDateTime(conversation?.updatedAt)}</span>
              </DialogDescription>
            </div>
          </div>
        </DialogHeader>

        {seedRecord ? (
          <div className="flex shrink-0 items-center gap-2 border-b border-border/40 bg-muted/25 px-5 py-2">
            <Sparkles size={13} className="shrink-0 text-muted-foreground" />
            <div className="min-w-0 flex-1 text-[11px] leading-4 text-muted-foreground">
              {seedProgress(seedRecord)?.long}
              {seedRecord.lastDistilledAt
                ? ` · 最近一次 ${formatDateTime(seedRecord.lastDistilledAt)}`
                : ""}
            </div>
            <SeedProgressBadge seedRecord={seedRecord} />
            <button
              type="button"
              disabled={seedResetting || !seedRecord.lastDistilledSeq}
              onClick={() => onResetSeed?.(seedRecord.id)}
              title="清掉这场对话的沉淀水位线，允许重新蒸馏"
              className="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:cursor-not-allowed disabled:opacity-40"
            >
              重置
            </button>
          </div>
        ) : null}

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-muted-foreground/20">
          {loading && messages.length === 0 ? (
            <div className="rounded-lg bg-muted/30 p-8 text-center text-sm text-muted-foreground">
              正在读取对话内容...
            </div>
          ) : messages.length === 0 ? (
            <div className="rounded-lg bg-muted/30 p-8 text-center text-sm text-muted-foreground">
              这个会话暂时没有可展示的消息。
            </div>
          ) : (
            <div className="space-y-3.5">
              {messages.map((message, index) => (
                <ConversationMessage key={message.id || index} message={message} />
              ))}
            </div>
          )}
        </div>

        {(hasPrev || hasNext) && (
          <div className="flex shrink-0 items-center justify-between border-t border-border/45 bg-card/80 px-4 py-2">
            <Button
              variant="ghost"
              size="sm"
              disabled={!hasPrev}
              onClick={onPrev}
              className="h-7 gap-1 text-xs text-muted-foreground hover:text-foreground"
            >
              <ChevronLeft size={14} />
              上一条
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={!hasNext}
              onClick={onNext}
              className="h-7 gap-1 text-xs text-muted-foreground hover:text-foreground"
            >
              下一条
              <ChevronRight size={14} />
            </Button>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/* =========================== 来源与采集设置弹窗 =========================== */

function CaptureSettingsDialog({
  open,
  onOpenChange,
  enabled,
  onEnabledChange,
  rows,
  onAuthorizedChange,
  onClear,
  nativeAvailable,
}) {
  const [tab, setTab] = React.useState("all");
  const [search, setSearch] = React.useState("");

  const filtered = React.useMemo(() => {
    const q = search.trim().toLowerCase();
    return (rows || []).filter((r) => {
      if (tab !== "all" && r.kind !== tab) return false;
      if (q && !String(r.agent?.name || "").toLowerCase().includes(q)) return false;
      return true;
    });
  }, [rows, tab, search]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[82vh] w-[calc(100vw-1.5rem)] max-w-xl flex-col gap-0 overflow-hidden rounded-xl border-border/60 p-0">
        <DialogHeader className="shrink-0 border-b border-border/45 px-5 pb-3.5 pt-4 pr-12 text-left">
          <DialogTitle className="text-base">来源与采集管理</DialogTitle>
          <DialogDescription className="text-xs">
            采集内容仅保存在本机。开启 Tree 沉淀后，被沉淀的内容会发送给你配置的模型服务。
          </DialogDescription>
        </DialogHeader>

        <div className="shrink-0 border-b border-border/40 bg-muted/20 px-5 py-3">
          <div className="flex items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="text-sm font-medium text-foreground">网页 AI 自动采集</div>
              <div className="mt-0.5 text-xs text-muted-foreground">
                {enabled
                  ? "已开启：已授权的网页 AI 对话将自动保存并按需送入 Tree 沉淀"
                  : "已暂停：所有网页 AI 来源暂不采集新对话"}
              </div>
            </div>
            <Switch checked={enabled} onCheckedChange={onEnabledChange} aria-label="对话采集总开关" />
          </div>
          {!nativeAvailable && (
            <div className="mt-2 inline-flex items-center gap-1.5 rounded-md bg-destructive/10 px-2.5 py-1 text-[11px] text-destructive">
              <AlertTriangle size={12} /> 网页端自动采集需要在桌面端运行
            </div>
          )}
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border/40 px-5 py-2.5">
          <div className="flex items-center gap-1 rounded-lg bg-muted/40 p-0.5">
            {SOURCE_KIND_OPTIONS.map((opt) => (
              <button
                key={opt.key}
                type="button"
                onClick={() => setTab(opt.key)}
                className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                  tab === opt.key
                    ? "bg-background text-foreground shadow-xs"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
          <div className="relative flex-1 min-w-[140px]">
            <Search size={12} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="搜索来源..."
              className="h-7 w-full rounded-md border border-border/50 bg-background/80 pl-7 pr-2 text-xs text-foreground placeholder:text-muted-foreground/70 focus:border-primary/40 focus:outline-none"
            />
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto px-3 py-2 scrollbar-thin scrollbar-track-transparent scrollbar-thumb-muted-foreground/20">
          {filtered.length === 0 ? (
            <div className="py-10 text-center text-xs text-muted-foreground">暂无匹配的 AI 来源</div>
          ) : (
            <div className="space-y-1">
              {filtered.map((row) => (
                <div
                  key={row.agent.id}
                  className="flex items-center gap-3 rounded-lg px-2.5 py-2 transition-colors hover:bg-muted/35"
                >
                  <AgentAvatar agent={row.agent} size="md" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span className="truncate text-sm font-medium text-foreground">{row.agent.name}</span>
                      <span
                        className={`rounded px-1.5 py-0.2 text-[10px] font-medium ${
                          row.isWeb
                            ? "bg-sky-500/10 text-sky-600 dark:text-sky-400"
                            : row.isGroup
                              ? "bg-violet-500/10 text-violet-600 dark:text-violet-400"
                              : "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                        }`}
                      >
                        {row.isWeb ? "Web" : row.isGroup ? "群聊" : "本地"}
                      </span>
                    </div>
                    <div className="mt-0.5 flex items-center gap-1.5 text-xs text-muted-foreground">
                      <span>{row.count} 条对话</span>
                      {row.updatedAt && (
                        <>
                          <span>·</span>
                          <span>{formatRelativeTime(row.updatedAt)}</span>
                        </>
                      )}
                    </div>
                  </div>
                  {!row.isExternal && row.count > 0 && (
                    <Button
                      variant="ghost"
                      size="icon"
                      onClick={() => onClear?.(row.agent)}
                      className="h-7 w-7 shrink-0 rounded-md text-muted-foreground hover:text-destructive"
                      title={`清空 ${row.agent.name} 的对话`}
                      aria-label={`清空 ${row.agent.name} 的对话`}
                    >
                      <Trash2 size={13} />
                    </Button>
                  )}
                  <Switch
                    checked={row.authorized}
                    disabled={row.isWeb && !enabled}
                    onCheckedChange={(val) => onAuthorizedChange?.(row, val)}
                    className="scale-[0.85] shrink-0"
                    aria-label={`${row.authorized ? "关闭" : "开启"} ${row.agent.name} 采集授权`}
                  />
                </div>
              ))}
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

/* =========================== 沉淀状态 & 消息渲染 =========================== */

function seedProgress(seedRecord) {
  if (!seedRecord) return null;
  const pending = seedRecord.pendingCount || 0;
  const distilled = (seedRecord.lastDistilledSeq || 0) > 0;
  if (!distilled) {
    return { tone: "todo", short: `${pending} 条待沉淀`, long: "尚未沉淀到 Tree" };
  }
  if (pending > 0) {
    return {
      tone: "partial",
      short: `${pending} 条新内容`,
      long: `已沉淀过，之后又有 ${pending} 条新内容`,
    };
  }
  return { tone: "done", short: "已沉淀", long: "已全部沉淀到 Tree" };
}

const SEED_TONE_CLASS = {
  todo: "bg-muted text-muted-foreground",
  partial: "bg-amber-500/10 text-amber-600 dark:text-amber-400",
  done: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
};

function SeedProgressBadge({ seedRecord }) {
  const progress = seedProgress(seedRecord);
  if (!progress) return null;
  return (
    <span
      className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium leading-none ${SEED_TONE_CLASS[progress.tone]}`}
    >
      {progress.short}
    </span>
  );
}

function escapeRegExp(string) {
  return string.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function HighlightText({ text, highlight }) {
  if (!highlight || !text) return <>{text || ""}</>;
  const trimmed = highlight.trim();
  if (!trimmed) return <>{text || ""}</>;
  const escaped = escapeRegExp(trimmed);
  const regex = new RegExp(`(${escaped})`, "gi");
  const parts = String(text).split(regex);
  return (
    <>
      {parts.map((part, i) =>
        part.toLowerCase() === trimmed.toLowerCase() ? (
          <mark key={i} className="rounded bg-primary/20 px-0.5 font-semibold not-italic text-primary">
            {part}
          </mark>
        ) : (
          part
        )
      )}
    </>
  );
}

function getMatchedSnippet(conversation, query) {
  if (!query) return null;
  const qLower = query.toLowerCase().trim();
  if (!qLower) return null;
  const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
  for (const m of messages) {
    const c = String(m?.content || "");
    const idx = c.toLowerCase().indexOf(qLower);
    if (idx !== -1) {
      const start = Math.max(0, idx - 25);
      const end = Math.min(c.length, idx + qLower.length + 45);
      const prefix = start > 0 ? "..." : "";
      const suffix = end < c.length ? "..." : "";
      const rolePrefix = isUserRole(m.role) ? "你: " : "AI: ";
      return rolePrefix + prefix + c.slice(start, end).replace(/\s+/g, " ") + suffix;
    }
  }
  return null;
}

function ConversationMessage({ message }) {
  const isUser = isUserRole(message?.role);
  const content = String(message?.content || "").trim();
  const reasoning = String(message?.reasoning || "").trim();
  const toolCalls = Array.isArray(message?.toolCalls) ? message.toolCalls : [];
  const [reasoningExpanded, setReasoningExpanded] = React.useState(false);
  const [toolsExpanded, setToolsExpanded] = React.useState(false);

  if (!content && !reasoning && toolCalls.length === 0) return null;

  return (
    <div className={`flex w-full ${isUser ? "justify-end" : "justify-start"}`}>
      <div className={`flex max-w-[94%] gap-2 md:max-w-[85%] ${isUser ? "flex-row-reverse" : "flex-row"}`}>
        <div
          className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-[10px] font-medium ${
            isUser ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground"
          }`}
        >
          {isUser ? "你" : "AI"}
        </div>
        <div className="min-w-0 flex-1 space-y-1.5">
          {!isUser && message?.senderName ? (
            <div className="px-0.5 text-[11px] font-medium text-muted-foreground">
              {message.senderName}
            </div>
          ) : null}

          {reasoning && !isUser && (
            <div className="overflow-hidden rounded-lg border border-border/40 bg-muted/20 text-xs">
              <button
                type="button"
                onClick={() => setReasoningExpanded((v) => !v)}
                className="flex w-full items-center justify-between px-2.5 py-1.5 text-left text-muted-foreground hover:text-foreground"
              >
                <span className="flex items-center gap-1.5 font-mono text-[11px]">
                  <Sparkles size={12} className="text-amber-500" />
                  思考过程
                </span>
                <ChevronRight
                  size={12}
                  className={`transition-transform duration-200 ${reasoningExpanded ? "rotate-90" : ""}`}
                />
              </button>
              {reasoningExpanded && (
                <div className="border-t border-border/20 px-3 pb-2.5 pt-1 text-[11px] leading-relaxed text-muted-foreground/90">
                  <MarkdownView content={reasoning} variant="agent" />
                </div>
              )}
            </div>
          )}

          {toolCalls.length > 0 && !isUser && (
            <div className="overflow-hidden rounded-lg border border-border/40 bg-muted/20 text-xs">
              <button
                type="button"
                onClick={() => setToolsExpanded((v) => !v)}
                className="flex w-full items-center justify-between px-2.5 py-1.5 text-left text-muted-foreground hover:text-foreground"
              >
                <span className="flex items-center gap-1.5 font-mono text-[11px]">
                  <Code2 size={12} className="text-primary" />
                  工具调用 ({toolCalls.length})
                </span>
                <ChevronRight
                  size={12}
                  className={`transition-transform duration-200 ${toolsExpanded ? "rotate-90" : ""}`}
                />
              </button>
              {toolsExpanded && (
                <div className="space-y-1.5 border-t border-border/20 px-2.5 pb-2 pt-1">
                  {toolCalls.map((tc, idx) => (
                    <div
                      key={tc.id || idx}
                      className="rounded border border-border/30 bg-background/80 p-2 font-mono text-[11px]"
                    >
                      <div className="font-semibold text-primary">{tc.name || "Tool"}</div>
                      {tc.arguments && (
                        <pre className="mt-1 max-h-36 overflow-auto whitespace-pre-wrap break-all text-[10px] text-muted-foreground">
                          {typeof tc.arguments === "string"
                            ? tc.arguments
                            : JSON.stringify(tc.arguments, null, 2)}
                        </pre>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {content && (
            <div
              className={`min-w-0 overflow-hidden rounded-lg px-3 py-2 ${
                isUser
                  ? "rounded-tr-sm bg-primary text-primary-foreground"
                  : "ai-msg-bubble rounded-tl-sm text-foreground"
              }`}
            >
              <MarkdownView content={content} variant={isUser ? "user" : "agent"} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/* =========================== 工具函数 =========================== */

function getMinTimestampForRange(range) {
  if (!range || range === "all") return null;
  const now = new Date();
  if (range === "today") {
    return new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  }
  if (range === "7d") return Date.now() - 7 * 24 * 60 * 60 * 1000;
  if (range === "30d") return Date.now() - 30 * 24 * 60 * 60 * 1000;
  if (range === "90d") return Date.now() - 90 * 24 * 60 * 60 * 1000;
  if (range === "year") {
    return new Date(now.getFullYear(), 0, 1).getTime();
  }
  return null;
}

function matchConversation(conversation, query) {
  const normalized = String(query || "").trim();
  if (!normalized) return true;

  const title = getConversationTitle(conversation);
  const preview = getConversationPreview(conversation);
  const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
  const qLower = normalized.toLowerCase();

  if (title.toLowerCase().includes(qLower)) return true;
  if (preview.toLowerCase().includes(qLower)) return true;
  if (String(conversation?.agent?.name || "").toLowerCase().includes(qLower)) return true;
  for (const m of messages) {
    const c = String(m?.content || "").toLowerCase();
    const r = String(m?.reasoning || "").toLowerCase();
    if (c.includes(qLower) || r.includes(qLower)) return true;
  }

  return false;
}

function latestConversationTime(conversations) {
  const times = conversations
    .map((conversation) => new Date(conversation?.updatedAt).getTime())
    .filter((time) => Number.isFinite(time));
  if (times.length === 0) return null;
  return new Date(Math.max(...times)).toISOString();
}

function getConversationPreview(conversation) {
  const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
  const previewMessage = [...messages].reverse().find((m) => String(m?.content || "").trim());
  const fallback = String(conversation?.preview || conversation?.title || "").trim();
  return String(previewMessage?.content || fallback || "暂无消息内容").replace(/\s+/g, " ").trim();
}

function isUserRole(role) {
  return role === "user" || role === "human";
}

function getConversationTitle(conversation, fallback = "会话详情") {
  const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
  const firstUserMessage = messages.find((m) => isUserRole(m?.role) && String(m?.content || "").trim());
  const userTitle = normalizeTitleText(firstUserMessage?.content);
  if (userTitle) return userTitle;
  return normalizeTitleText(conversation?.title) || fallback;
}

function normalizeTitleText(text) {
  return String(text || "")
    .replace(/\s+/g, " ")
    .trim();
}

function formatDateTime(ts) {
  if (!ts) return "未知时间";
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? "未知时间" : d.toLocaleString();
}

function formatRelativeTime(ts) {
  if (!ts) return "暂无";
  const time = new Date(ts).getTime();
  if (!Number.isFinite(time)) return "暂无";
  const diff = Date.now() - time;
  const minute = 60 * 1000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (diff < minute) return "刚刚";
  if (diff < hour) return `${Math.floor(diff / minute)} 分钟前`;
  if (diff < day) return `${Math.floor(diff / hour)} 小时前`;
  if (diff < 7 * day) return `${Math.floor(diff / day)} 天前`;
  return new Date(ts).toLocaleDateString();
}

function formatCompactTime(ts) {
  if (!ts) return "未知时间";
  const d = new Date(ts);
  const time = d.getTime();
  if (!Number.isFinite(time)) return "未知时间";
  const diff = Date.now() - time;
  const minute = 60 * 1000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (diff >= 0 && diff < minute) return "刚刚";
  if (diff >= 0 && diff < hour) return `${Math.floor(diff / minute)} 分钟前`;
  if (diff >= 0 && diff < day) return `${Math.floor(diff / hour)} 小时前`;
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  if (d.getFullYear() === now.getFullYear()) {
    return `${pad(d.getMonth() + 1)}/${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  return `${d.getFullYear()}/${pad(d.getMonth() + 1)}/${pad(d.getDate())}`;
}

function AgentAvatar({ agent, size = "md" }) {
  const sizeClass =
    size === "lg"
      ? "w-10 h-10 rounded-xl"
      : size === "xs"
        ? "w-5 h-5 rounded-md"
        : "w-8 h-8 rounded-lg";
  const px = size === "lg" ? 40 : size === "xs" ? 20 : 32;

  if (agent?.id === GROUP_SOURCE_ID) {
    return (
      <div
        className={`${sizeClass} flex shrink-0 items-center justify-center bg-violet-500/10 text-violet-600 dark:text-violet-400`}
      >
        <MessageSquareText size={size === "lg" ? 20 : size === "xs" ? 12 : 16} />
      </div>
    );
  }
  return (
    <div className={`${sizeClass} flex shrink-0 items-center justify-center overflow-hidden bg-muted`}>
      <StandardAgentAvatar
        agentId={agent?.id}
        agentType={agent?.type}
        avatar={agent?.avatar}
        name={agent?.name}
        url={agent?.metadata?.url}
        size={px}
        imageClassName="w-full h-full object-cover"
        brandClassName={size === "lg" ? "p-1.5" : size === "xs" ? "p-0.5" : "p-1"}
        textClassName={size === "lg" ? "text-lg" : size === "xs" ? "text-[10px]" : "text-sm"}
      />
    </div>
  );
}
