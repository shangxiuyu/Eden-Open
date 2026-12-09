import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  Bot,
  Check,
  ChevronDown,
  Clock,
  FolderOpen,
  History,
  Loader2,
  Search,
  Send,
  Trash2,
  X,
} from "lucide-react";
import type { Session, AgentDefinition } from "@shared/types";
import { isFavoritesContactSession } from "~/constants/favoritesContact";
import { fuzzyMatchFields } from "~/utils/fuzzySearch";
import { cn } from "~/lib/utils";
import { useEdenStore } from "~/store/useEdenStore";
import { captureKeyForAgent } from "~/store/useSeedStore";
import { AgentAvatar } from "@/components/common/AgentAvatar";

export type ViewMode = "recent" | "ai" | "project";

export interface SessionRecordPickerProps {
  sessions: Session[];
  currentSessionId: string;
  onSelect: (session: Session) => Promise<void>;
  onDelete: (sessionId: string) => Promise<void>;
  onClose: () => void;
  agents?: AgentDefinition[];
  initialViewMode?: ViewMode;
}

export type ProjectFilter = { id: string; label: string; path?: string; count: number };
export type ProjectGroup = { id: string; label: string; path?: string; sessions: Session[] };

export type AiFilter = { id: string; label: string; avatar?: string; count: number };
export type AiGroup = { id: string; name: string; avatar?: string; isGroup?: boolean; sessions: Session[] };

export type RecencyBucketId = "today" | "yesterday" | "week" | "earlier";
export type RecencyFilter = { id: string; label: string; count: number };
export type RecencyGroup = { id: RecencyBucketId; label: string; sessions: Session[] };

export interface SessionAiInfo {
  id: string;
  name: string;
  avatar: string;
  isGroup: boolean;
}

export const UNASSIGNED_PROJECT_ID = "__unassigned_project__";

export function getSessionProjectPath(session: Session): string {
  const workingDir = session.metadata?.working_dir ?? session.metadata?.workingDir;
  return typeof workingDir === "string" ? workingDir.trim() : "";
}

export function projectLabelForPath(path: string): string {
  if (!path) return "未归档项目";
  const segments = path.split(/[\\/]/).filter(Boolean);
  return segments[segments.length - 1] || path;
}

export function groupSessionsByProject(sessions: Session[]): ProjectGroup[] {
  const groups = new Map<string, ProjectGroup>();

  sessions.forEach((session) => {
    const path = getSessionProjectPath(session);
    const id = path || UNASSIGNED_PROJECT_ID;
    const existing = groups.get(id);
    if (existing) {
      existing.sessions.push(session);
      return;
    }
    groups.set(id, {
      id,
      label: projectLabelForPath(path),
      path: path || undefined,
      sessions: [session],
    });
  });

  return Array.from(groups.values())
    .map((group) => ({
      ...group,
      sessions: [...group.sessions].sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0)),
    }))
    .sort((a, b) => {
      if (a.id === UNASSIGNED_PROJECT_ID) return 1;
      if (b.id === UNASSIGNED_PROJECT_ID) return -1;
      return (b.sessions[0]?.updatedAt || 0) - (a.sessions[0]?.updatedAt || 0);
    });
}

export function getSessionAiInfo(
  session: Session,
  agentsById?: Map<string, AgentDefinition>
): SessionAiInfo {
  const isGroup =
    session.type === "group" ||
    session.id.startsWith("grp_") ||
    (session.metadata as any)?.channel === "group";

  if (isGroup) {
    const orchestratorId = (session as any).orchestratorId;
    const orchestrator = orchestratorId && agentsById ? agentsById.get(orchestratorId) : undefined;
    return {
      id: orchestrator ? `group_${orchestrator.id}` : "group",
      name: orchestrator ? `群聊 (${orchestrator.name})` : (session.name || "群聊会话"),
      avatar: session.avatar || orchestrator?.avatar || "",
      isGroup: true,
    };
  }

  const agentId =
    (session as any).agentId ||
    (session.metadata as any)?.agentId ||
    "";
  const agent = agentId && agentsById ? agentsById.get(agentId) : undefined;
  const name =
    agent?.name ||
    (session as any).agentName ||
    (session.metadata as any)?.agentName ||
    session.name ||
    "AI 助手";
  const avatar =
    agent?.avatar ||
    session.avatar ||
    (session.metadata as any)?.avatar ||
    "";

  return {
    id: agentId || name,
    name,
    avatar,
    isGroup: false,
  };
}

export function groupSessionsByAi(
  sessions: Session[],
  agentsById?: Map<string, AgentDefinition>
): AiGroup[] {
  const groups = new Map<string, AiGroup>();

  sessions.forEach((session) => {
    const aiInfo = getSessionAiInfo(session, agentsById);
    const existing = groups.get(aiInfo.id);
    if (existing) {
      existing.sessions.push(session);
      if (!existing.avatar && aiInfo.avatar) existing.avatar = aiInfo.avatar;
      return;
    }
    groups.set(aiInfo.id, {
      id: aiInfo.id,
      name: aiInfo.name,
      avatar: aiInfo.avatar,
      isGroup: aiInfo.isGroup,
      sessions: [session],
    });
  });

  return Array.from(groups.values())
    .map((group) => ({
      ...group,
      sessions: [...group.sessions].sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0)),
    }))
    .sort((a, b) => {
      const latestA = a.sessions[0]?.updatedAt || 0;
      const latestB = b.sessions[0]?.updatedAt || 0;
      return latestB - latestA;
    });
}

export function getRecencyBucket(timestamp: number, now = Date.now()): RecencyBucketId {
  const nowDate = new Date(now);
  const startOfToday = new Date(nowDate.getFullYear(), nowDate.getMonth(), nowDate.getDate()).getTime();
  const startOfYesterday = startOfToday - 24 * 60 * 60 * 1000;
  const sevenDaysAgo = startOfToday - 6 * 24 * 60 * 60 * 1000;

  if (timestamp >= startOfToday) {
    return "today";
  }
  if (timestamp >= startOfYesterday) {
    return "yesterday";
  }
  if (timestamp >= sevenDaysAgo) {
    return "week";
  }
  return "earlier";
}

export function groupSessionsByRecency(sessions: Session[], now = Date.now()): RecencyGroup[] {
  const buckets: Record<RecencyBucketId, Session[]> = {
    today: [],
    yesterday: [],
    week: [],
    earlier: [],
  };

  const sorted = [...sessions].sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));

  sorted.forEach((session) => {
    const bucket = getRecencyBucket(session.updatedAt || session.createdAt || 0, now);
    buckets[bucket].push(session);
  });

  const definitions: { id: RecencyBucketId; label: string }[] = [
    { id: "today", label: "今天" },
    { id: "yesterday", label: "昨天" },
    { id: "week", label: "近7天" },
    { id: "earlier", label: "更早" },
  ];

  return definitions
    .filter((def) => buckets[def.id].length > 0)
    .map((def) => ({
      id: def.id,
      label: def.label,
      sessions: buckets[def.id],
    }));
}

export function formatSessionDateTime(timestamp?: number, now = Date.now()): string {
  if (!timestamp) return "";
  const date = new Date(timestamp);
  const nowDate = new Date(now);

  const isToday =
    date.getFullYear() === nowDate.getFullYear() &&
    date.getMonth() === nowDate.getMonth() &&
    date.getDate() === nowDate.getDate();

  const pad = (n: number) => String(n).padStart(2, "0");
  const timeStr = `${pad(date.getHours())}:${pad(date.getMinutes())}`;

  if (isToday) {
    return timeStr;
  }

  const yesterday = new Date(nowDate.getFullYear(), nowDate.getMonth(), nowDate.getDate() - 1);
  const isYesterday =
    date.getFullYear() === yesterday.getFullYear() &&
    date.getMonth() === yesterday.getMonth() &&
    date.getDate() === yesterday.getDate();

  if (isYesterday) {
    return `昨天 ${timeStr}`;
  }

  const isSameYear = date.getFullYear() === nowDate.getFullYear();
  if (isSameYear) {
    return `${date.getMonth() + 1}/${date.getDate()}`;
  }

  return `${date.getFullYear()}/${date.getMonth() + 1}/${date.getDate()}`;
}

/** Selects one complete historical session to attach to the current chat. */
export function SessionRecordPicker({
  sessions,
  currentSessionId,
  onSelect,
  onDelete,
  onClose,
  agents,
  initialViewMode,
}: SessionRecordPickerProps) {
  const [query, setQuery] = useState("");
  // 一级分类：浓缩为下拉框，默认按时间（recent）
  const [viewMode, setViewMode] = useState<ViewMode>(() => {
    if (initialViewMode) return initialViewMode;
    try {
      const saved = localStorage.getItem("eden_session_record_picker_mode");
      if (saved === "recent" || saved === "ai" || saved === "project") return saved;
    } catch {
      // ignore
    }
    return "recent";
  });

  const [dropdownOpen, setDropdownOpen] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);

  // 二级筛选状态（在一行展示）
  const [recentFilterId, setRecentFilterId] = useState<string>("all");
  const [aiFilterId, setAiFilterId] = useState<string>("all");
  const [projectFilterId, setProjectFilterId] = useState<string>("all");

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [sessionPendingDelete, setSessionPendingDelete] = useState<Session | null>(null);
  const [isDeleting, setIsDeleting] = useState(false);
  const [error, setError] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const storeAgents = useEdenStore((state) => state.agents);
  const effectiveAgents = agents || storeAgents || [];
  const agentsById = useMemo(
    () => new Map(effectiveAgents.map((a) => [a.id, a])),
    [effectiveAgents]
  );

  // Seed 同步：本机其他 AI 客户端（后端分页 + SQL 检索）与桌面端网页 AI 采集
  const EXTERNAL_PAGE_SIZE = 50;
  const [extSourcesMeta, setExtSourcesMeta] = useState<any[]>([]);
  const [extItems, setExtItems] = useState<any[]>([]);
  const [extTotal, setExtTotal] = useState(0);
  const [extHasMore, setExtHasMore] = useState(false);
  const [extLoading, setExtLoading] = useState(false);
  const [webCaptureSessions, setWebCaptureSessions] = useState<Session[]>([]);
  const [debouncedQuery, setDebouncedQuery] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQuery(query.trim()), 200);
    return () => clearTimeout(timer);
  }, [query]);

  // 映射：AI 筛选 id -> 对应的外部 source id 列表（支持同名合并，如 claude-code -> claude）
  const extSourcesByAiId = useMemo(() => {
    const map = new Map<string, string[]>();
    for (const src of extSourcesMeta) {
      if (!src?.source) continue;
      const mergeIds: string[] = Array.isArray(src.mergeAgentIds) ? src.mergeAgentIds : [];
      const matched = mergeIds.find((id) => {
        const a = agentsById.get(id);
        return a && a.type !== "web" && (a as any).category !== "web";
      });
      const aiId = matched || `external:${src.source}`;
      const list = map.get(aiId) || [];
      if (!list.includes(src.source)) list.push(src.source);
      map.set(aiId, list);
    }
    return map;
  }, [extSourcesMeta, agentsById]);

  const activeExternalSourceParam = useMemo(() => {
    if (viewMode !== "ai" || aiFilterId === "all") return "";
    const list = extSourcesByAiId.get(aiFilterId);
    return list && list.length > 0 ? list.join(",") : "";
  }, [viewMode, aiFilterId, extSourcesByAiId]);

  const fetchExternalPage = useCallback(
    async ({
      source = "",
      q = "",
      offset = 0,
      append = false,
    }: {
      source?: string;
      q?: string;
      offset?: number;
      append?: boolean;
    }) => {
      setExtLoading(true);
      try {
        const qs = new URLSearchParams({
          offset: String(offset),
          limit: String(EXTERNAL_PAGE_SIZE),
        });
        if (source) qs.set("source", source);
        if (q) qs.set("q", q);
        const res = await fetch(`/api/seed/external/conversations?${qs.toString()}`);
        const data = await res.json();
        if (!data?.success) return;
        if (Array.isArray(data.sources) && data.sources.length > 0) {
          setExtSourcesMeta(data.sources);
        }
        const incoming = Array.isArray(data.conversations) ? data.conversations : [];
        setExtItems((prev) => {
          const base = append ? prev : [];
          const seen = new Set(base.map((x) => `${x.source}:${x.convId}`));
          const merged = [...base];
          for (const item of incoming) {
            const k = `${item.source}:${item.convId}`;
            if (item?.convId && !seen.has(k)) {
              seen.add(k);
              merged.push(item);
            }
          }
          return merged;
        });
        setExtTotal(Number(data.total || incoming.length));
        setExtHasMore(Boolean(data.hasMore));
      } catch {
        /* 外部历史不可用时静默降级，仅展示 Eden 会话 */
      } finally {
        setExtLoading(false);
      }
    },
    []
  );

  // 打开弹窗、切换 AI 筛选或输入搜索词时拉取对应外部历史第 1 页
  useEffect(() => {
    void fetchExternalPage({
      source: activeExternalSourceParam,
      q: debouncedQuery,
      offset: 0,
      append: false,
    });
  }, [activeExternalSourceParam, debouncedQuery, fetchExternalPage]);

  // 读取桌面端已采集的网页 AI 会话
  useEffect(() => {
    const api = typeof window !== "undefined" ? (window as any).ahubCapture : undefined;
    if (!api?.get) return;
    const webAgents = effectiveAgents.filter(
      (a) => a && (a.type === "web" || (a as any).category === "web")
    );
    if (webAgents.length === 0) return;
    let cancelled = false;
    (async () => {
      const collected: Session[] = [];
      for (const agent of webAgents) {
        try {
          const res = await api.get(captureKeyForAgent(agent.id));
          const convs = Array.isArray(res?.conversations) ? res.conversations : [];
          for (const conv of convs) {
            const msgs = Array.isArray(conv?.messages) ? conv.messages : [];
            if (!conv?.convId || msgs.length === 0) continue;
            const lastMsg = [...msgs].reverse().find((m: any) => String(m?.content || "").trim());
            const firstUser = msgs.find(
              (m: any) => (m?.role === "user" || m?.role === "human") && String(m?.content || "").trim()
            );
            const ts = new Date(conv.updatedAt || Date.now()).getTime() || Date.now();
            const title = String(conv.title || firstUser?.content || agent.name || "网页对话")
              .replace(/\s+/g, " ")
              .trim()
              .slice(0, 80);
            collected.push({
              id: `webcap:${agent.id}:${conv.convId}`,
              name: title,
              type: "direct",
              agentId: agent.id,
              avatar: agent.avatar,
              createdAt: ts,
              updatedAt: ts,
              lastMessage: {
                id: `webcap-last-${conv.convId}`,
                content: String(lastMsg?.content || title).replace(/\s+/g, " ").trim().slice(0, 140),
                senderName: agent.name,
                timestamp: ts,
              } as any,
              metadata: {
                agentId: agent.id,
                agentName: agent.name,
                seedOrigin: "web_capture",
                webMessages: msgs,
                readOnly: true,
              },
            } as Session);
          }
        } catch {
          // ignore individual web capture failure
        }
      }
      if (!cancelled) setWebCaptureSessions(collected);
    })();
    return () => {
      cancelled = true;
    };
  }, [effectiveAgents]);

  const externalSessions = useMemo<Session[]>(() => {
    return extItems.map((raw) => {
      const mergeIds: string[] = Array.isArray(raw.mergeAgentIds) ? raw.mergeAgentIds : [];
      const matchedAgentId = mergeIds.find((id) => {
        const a = agentsById.get(id);
        return a && a.type !== "web" && (a as any).category !== "web";
      });
      const resolvedAgentId = matchedAgentId || `external:${raw.source}`;
      const matchedAgent = matchedAgentId ? agentsById.get(matchedAgentId) : undefined;
      const ts = new Date(raw.updatedAt || Date.now()).getTime() || Date.now();
      const title = String(raw.title || `${raw.sourceLabel || raw.source} 对话`).trim();
      return {
        id: `ext:${raw.source}:${raw.convId}`,
        name: title,
        type: "direct",
        agentId: resolvedAgentId,
        avatar: matchedAgent?.avatar || "",
        createdAt: ts,
        updatedAt: ts,
        lastMessage: {
          id: `ext-last-${raw.convId}`,
          content: String(raw.preview || title),
          senderName: matchedAgent?.name || raw.sourceLabel || raw.source,
          timestamp: ts,
        } as any,
        metadata: {
          agentId: resolvedAgentId,
          agentName: matchedAgent?.name || raw.sourceLabel || raw.source,
          seedOrigin: "external",
          externalSource: raw.source,
          externalConvId: raw.convId,
          sourceLabel: raw.sourceLabel || raw.source,
          readOnly: true,
        },
      } as Session;
    });
  }, [extItems, agentsById]);

  const edenCandidates = useMemo(
    () =>
      sessions.filter(
        (session) =>
          session.id !== currentSessionId &&
          !session.id.startsWith("sess_ml") &&
          !isFavoritesContactSession(session)
      ),
    [currentSessionId, sessions]
  );

  const candidates = useMemo(() => {
    const merged = [...edenCandidates, ...webCaptureSessions, ...externalSessions];
    return merged.sort((a, b) => (b.updatedAt || b.createdAt || 0) - (a.updatedAt || a.createdAt || 0));
  }, [edenCandidates, webCaptureSessions, externalSessions]);

  const totalKnownExternalCount = useMemo(
    () => extSourcesMeta.reduce((sum, s) => sum + Number(s?.totalCount || 0), 0),
    [extSourcesMeta]
  );
  const headerTotalCount = useMemo(() => {
    const extCount = totalKnownExternalCount > 0 ? totalKnownExternalCount : extTotal;
    return edenCandidates.length + webCaptureSessions.length + extCount;
  }, [edenCandidates.length, webCaptureSessions.length, totalKnownExternalCount, extTotal]);

  // 1. 最近时间二级筛选胶囊
  const recentFilters = useMemo<RecencyFilter[]>(() => {
    const counts = { today: 0, yesterday: 0, week: 0, earlier: 0 };
    const now = Date.now();
    candidates.forEach((s) => {
      const bucket = getRecencyBucket(s.updatedAt || s.createdAt || 0, now);
      counts[bucket] += 1;
    });

    const list: RecencyFilter[] = [
      { id: "all", label: "全部", count: candidates.length },
    ];
    if (counts.today > 0) list.push({ id: "today", label: "今天", count: counts.today });
    if (counts.yesterday > 0) list.push({ id: "yesterday", label: "昨天", count: counts.yesterday });
    if (counts.week > 0) list.push({ id: "week", label: "近7天", count: counts.week });
    if (counts.earlier > 0) list.push({ id: "earlier", label: "更早", count: counts.earlier });
    return list;
  }, [candidates]);

  // 2. AI 二级筛选胶囊（合并 Eden 会话、网页 AI 与本机全部外部来源的真实计数）
  const aiFilters = useMemo<AiFilter[]>(() => {
    const counts = new Map<string, { label: string; avatar: string; count: number }>();
    [...edenCandidates, ...webCaptureSessions].forEach((session) => {
      const ai = getSessionAiInfo(session, agentsById);
      const existing = counts.get(ai.id);
      if (existing) {
        existing.count += 1;
        if (!existing.avatar && ai.avatar) existing.avatar = ai.avatar;
      } else {
        counts.set(ai.id, { label: ai.name, avatar: ai.avatar, count: 1 });
      }
    });
    extSourcesMeta.forEach((src) => {
      if (!src?.source) return;
      const mergeIds: string[] = Array.isArray(src.mergeAgentIds) ? src.mergeAgentIds : [];
      const matchedAgentId = mergeIds.find((id) => {
        const a = agentsById.get(id);
        return a && a.type !== "web" && (a as any).category !== "web";
      });
      const aiId = matchedAgentId || `external:${src.source}`;
      const matchedAgent = matchedAgentId ? agentsById.get(matchedAgentId) : undefined;
      const label = matchedAgent?.name || src.label || src.source;
      const avatar = matchedAgent?.avatar || "";
      const addCount = Number(src.totalCount || 0);
      const existing = counts.get(aiId);
      if (existing) {
        existing.count += addCount;
        if (!existing.avatar && avatar) existing.avatar = avatar;
      } else if (addCount > 0) {
        counts.set(aiId, { label, avatar, count: addCount });
      }
    });

    const list: AiFilter[] = Array.from(counts.entries())
      .map(([id, info]) => ({
        id,
        label: info.label,
        avatar: info.avatar,
        count: info.count,
      }))
      .sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, "zh-CN"));

    return [{ id: "all", label: "全部 AI", count: headerTotalCount, avatar: "" }, ...list];
  }, [edenCandidates, webCaptureSessions, extSourcesMeta, agentsById, headerTotalCount]);

  // 3. 项目二级筛选胶囊
  const projectFilters = useMemo<ProjectFilter[]>(() => {
    const counts = new Map<string, number>();
    candidates.forEach((session) => {
      const path = getSessionProjectPath(session);
      const id = path || UNASSIGNED_PROJECT_ID;
      counts.set(id, (counts.get(id) || 0) + 1);
    });

    const filters = Array.from(counts.entries())
      .map(([id, count]) => ({
        id,
        count,
        label: projectLabelForPath(id === UNASSIGNED_PROJECT_ID ? "" : id),
        path: id === UNASSIGNED_PROJECT_ID ? undefined : id,
      }))
      .sort((a, b) => {
        if (a.id === UNASSIGNED_PROJECT_ID) return 1;
        if (b.id === UNASSIGNED_PROJECT_ID) return -1;
        return b.count - a.count || a.label.localeCompare(b.label, "zh-CN");
      });

    return [{ id: "all", label: "全部项目", count: candidates.length }, ...filters];
  }, [candidates]);

  // 搜索过滤
  const searchFiltered = useMemo(() => {
    const normalizedQuery = query.trim();
    if (!normalizedQuery) return candidates;
    return candidates.filter((session) => {
      const aiInfo = getSessionAiInfo(session, agentsById);
      return fuzzyMatchFields(
        [
          session.name,
          session.summary,
          session.lastMessage?.senderName,
          session.lastMessage?.content,
          getSessionProjectPath(session),
          aiInfo.name,
        ],
        normalizedQuery
      );
    });
  }, [candidates, query, agentsById]);

  // 依据二级筛选过滤会话
  // 1. 最近时间过滤
  const recentFiltered = useMemo(() => {
    if (recentFilterId === "all") return searchFiltered;
    const now = Date.now();
    return searchFiltered.filter(
      (s) => getRecencyBucket(s.updatedAt || s.createdAt || 0, now) === recentFilterId
    );
  }, [searchFiltered, recentFilterId]);

  const recentGroups = useMemo(
    () => groupSessionsByRecency(recentFiltered),
    [recentFiltered]
  );

  // 2. AI 过滤
  const aiFiltered = useMemo(() => {
    if (aiFilterId === "all") return searchFiltered;
    return searchFiltered.filter((s) => getSessionAiInfo(s, agentsById).id === aiFilterId);
  }, [searchFiltered, aiFilterId, agentsById]);

  const aiGroups = useMemo(
    () => groupSessionsByAi(aiFiltered, agentsById),
    [aiFiltered, agentsById]
  );

  // 3. 项目过滤
  const projectFiltered = useMemo(() => {
    if (projectFilterId === "all") return searchFiltered;
    return searchFiltered.filter((s) => {
      const path = getSessionProjectPath(s);
      return (path || UNASSIGNED_PROJECT_ID) === projectFilterId;
    });
  }, [searchFiltered, projectFilterId]);

  const projectGroups = useMemo(
    () => groupSessionsByProject(projectFiltered),
    [projectFiltered]
  );

  const displayedCount = useMemo(() => {
    if (viewMode === "recent") return recentFiltered.length;
    if (viewMode === "ai") return aiFiltered.length;
    return projectFiltered.length;
  }, [viewMode, recentFiltered, aiFiltered, projectFiltered]);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  // 点击外部关闭下拉框
  useEffect(() => {
    if (!dropdownOpen) return;
    const onMouseDown = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener("mousedown", onMouseDown);
    return () => document.removeEventListener("mousedown", onMouseDown);
  }, [dropdownOpen]);

  const handleViewModeChange = (mode: ViewMode) => {
    setViewMode(mode);
    try {
      localStorage.setItem("eden_session_record_picker_mode", mode);
    } catch {
      // ignore
    }
    setRecentFilterId("all");
    setAiFilterId("all");
    setProjectFilterId("all");
    setSelectedId(null);
    setError("");
  };

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape" && dropdownOpen) {
        setDropdownOpen(false);
        return;
      }
      if (event.target instanceof HTMLInputElement || event.target instanceof HTMLButtonElement) return;
      if (event.key === "Escape" && !isSubmitting && !isDeleting) {
        if (sessionPendingDelete) {
          setSessionPendingDelete(null);
        } else {
          onClose();
        }
      }
      if (event.key === "Enter" && selectedId && !isSubmitting && !sessionPendingDelete && !isDeleting) {
        const selected = candidates.find((session) => session.id === selectedId);
        if (selected) void submit(selected);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  const submit = async (session: Session) => {
    setIsSubmitting(true);
    setError("");
    try {
      await onSelect(session);
      onClose();
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "聊天记录加载失败");
    } finally {
      setIsSubmitting(false);
    }
  };

  const confirmDelete = async () => {
    if (!sessionPendingDelete) return;
    setIsDeleting(true);
    setError("");
    try {
      await onDelete(sessionPendingDelete.id);
      setSelectedId((current) => (current === sessionPendingDelete.id ? null : current));
      setSessionPendingDelete(null);
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : "删除会话失败");
    } finally {
      setIsDeleting(false);
    }
  };

  const selected = candidates.find((session) => session.id === selectedId) || null;
  const dialogBusy = isSubmitting || isDeleting;

  const renderSessionItem = (session: Session) => {
    const checked = selectedId === session.id;
    const aiInfo = getSessionAiInfo(session, agentsById);
    const projectPath = getSessionProjectPath(session);
    const projectLabel = projectPath ? projectLabelForPath(projectPath) : null;
    const formattedTime = formatSessionDateTime(session.updatedAt || session.createdAt);

    return (
      <div
        key={session.id}
        role="button"
        tabIndex={0}
        aria-pressed={checked}
        onClick={() => {
          if (dialogBusy) return;
          setSelectedId(session.id);
          setError("");
        }}
        onDoubleClick={() => {
          if (dialogBusy) return;
          void submit(session);
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            if (!dialogBusy) {
              setSelectedId(session.id);
              setError("");
            }
          }
        }}
        className={cn(
          "group flex w-full cursor-pointer items-start gap-3 rounded-xl border px-3.5 py-2.5 text-left outline-none transition-all focus-visible:ring-2 focus-visible:ring-primary/30",
          checked
            ? "border-primary/40 bg-primary/5 shadow-xs"
            : "border-transparent hover:border-border/60 hover:bg-premium-bg-hover/80"
        )}
      >
        {/* Selector radio */}
        <span
          className={cn(
            "mt-1.5 flex size-4 flex-shrink-0 items-center justify-center rounded-full border transition-colors",
            checked
              ? "border-primary bg-primary text-primary-foreground shadow-xs"
              : "border-muted-foreground/35 group-hover:border-primary/60"
          )}
        >
          {checked && <Check size={10} strokeWidth={3} />}
        </span>

        {/* AI Avatar */}
        <div className="size-8.5 rounded-lg overflow-hidden flex-shrink-0 bg-muted/40 border border-border/40 flex items-center justify-center mt-0.5 shadow-xs">
          <AgentAvatar
            agentId={aiInfo.id}
            avatar={aiInfo.avatar}
            name={aiInfo.name}
            size={34}
            imageClassName="w-full h-full object-cover"
            textClassName="text-xs font-semibold"
          />
        </div>

        {/* Main Details */}
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline gap-2">
            <span className="min-w-0 font-medium text-sm text-foreground truncate">
              {session.name || aiInfo.name || "未命名会话"}
            </span>

            {/* Project tag (when not in project view) */}
            {projectLabel && viewMode !== "project" && (
              <span
                className="inline-flex items-center gap-1 px-1.5 py-0.2 rounded text-[10px] font-normal bg-muted/70 text-muted-foreground border border-border/40 max-w-28 truncate flex-shrink-0"
                title={projectPath}
              >
                <FolderOpen size={10} className="flex-shrink-0 opacity-70" />
                <span className="truncate">{projectLabel}</span>
              </span>
            )}

            {/* AI tag (when in project view) */}
            {viewMode === "project" && aiInfo.name && (
              <span className="inline-flex items-center gap-1 px-1.5 py-0.2 rounded text-[10px] font-normal bg-primary/10 text-primary border border-primary/20 max-w-24 truncate flex-shrink-0">
                <Bot size={10} className="flex-shrink-0 opacity-80" />
                <span className="truncate">{aiInfo.name}</span>
              </span>
            )}

            <span className="ml-auto flex-shrink-0 text-xs text-muted-foreground/80 tabular-nums">
              {formattedTime}
            </span>
          </div>

          {/* Snippet */}
          <p className="mt-0.5 line-clamp-1 text-xs text-muted-foreground break-all">
            {session.lastMessage?.content || session.summary || "暂无消息预览"}
          </p>
        </div>

        {/* Delete action (hidden for read-only local/web Seed histories) */}
        {!(session.metadata as any)?.readOnly && (
          <button
            type="button"
            aria-label={`删除会话：${session.name || "未命名会话"}`}
            title="删除会话"
            disabled={dialogBusy}
            onClick={(event) => {
              event.stopPropagation();
              setSessionPendingDelete(session);
              setError("");
            }}
            className="flex size-7 flex-shrink-0 items-center justify-center rounded-md text-muted-foreground/60 transition-colors hover:bg-destructive/10 hover:text-destructive disabled:cursor-not-allowed disabled:opacity-50 sm:opacity-0 sm:group-hover:opacity-100 sm:group-focus-within:opacity-100 focus-visible:opacity-100"
          >
            <Trash2 size={14} />
          </button>
        )}
      </div>
    );
  };

  const dialog = (
    <div
      className="fixed inset-0 z-[200] flex items-center justify-center bg-black/55 px-3 py-5 backdrop-blur-sm animate-in fade-in duration-150"
      role="dialog"
      aria-modal="true"
      aria-labelledby="session-record-picker-title"
      onClick={() => !dialogBusy && !sessionPendingDelete && onClose()}
    >
      <div
        className="flex h-[min(760px,88vh)] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-premium-border bg-popover shadow-2xl animate-in zoom-in-95 slide-in-from-bottom-2 duration-200"
        onClick={(event) => event.stopPropagation()}
      >
        {/* Header */}
        <header className="flex items-center justify-between border-b border-border/50 px-5 py-3.5 sm:px-6">
          <div className="flex items-center gap-2.5 min-w-0">
            <History className="size-4.5 text-primary flex-shrink-0" />
            <h2 id="session-record-picker-title" className="text-base font-semibold text-foreground">
              聊天记录
            </h2>
            <span className="rounded-full bg-muted/80 px-2 py-0.5 text-xs text-muted-foreground tabular-nums">
              共 {headerTotalCount} 条会话
            </span>
            {query && (
              <span className="text-xs text-muted-foreground truncate hidden sm:inline">
                · 匹配 {displayedCount} 条
              </span>
            )}
          </div>
          <button
            type="button"
            aria-label="关闭聊天记录"
            title="关闭"
            disabled={dialogBusy}
            onClick={onClose}
            className="flex size-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50 cursor-pointer"
          >
            <X size={18} />
          </button>
        </header>

        {/* 顶部控制区：第一行搜索+一级下拉，第二行单行展示对应的二级筛选胶囊 */}
        <div className="border-b border-border/50 bg-background px-4 py-2.5 sm:px-6 space-y-2">
          {/* 第一行：搜索框 + 一级分类下拉框 */}
          <div className="flex items-center gap-2">
            <label className="flex h-9 flex-1 items-center gap-2 rounded-lg border border-border/70 bg-muted/20 px-3 shadow-xs focus-within:border-primary/60 focus-within:ring-2 focus-within:ring-primary/10 focus-within:bg-background transition-all">
              <Search className="size-4 flex-shrink-0 text-muted-foreground" />
              <input
                ref={inputRef}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={
                  viewMode === "recent"
                    ? "搜索聊天记录..."
                    : viewMode === "ai"
                      ? "搜索 AI 名称、会话或消息..."
                      : "搜索项目名称、路径或会话..."
                }
                aria-label="搜索聊天记录"
                className="min-w-0 flex-1 border-none bg-transparent text-xs sm:text-sm text-foreground outline-none placeholder:text-muted-foreground"
              />
              {query && (
                <button
                  type="button"
                  aria-label="清空搜索"
                  onClick={() => setQuery("")}
                  className="flex size-5 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground cursor-pointer"
                >
                  <X size={13} />
                </button>
              )}
            </label>

            {/* 一级分类下拉框：按时间 / 按 AI / 按项目 */}
            <div className="relative shrink-0" ref={dropdownRef}>
              <button
                type="button"
                onClick={() => setDropdownOpen((v) => !v)}
                className="flex h-9 items-center gap-1.5 rounded-lg border border-border/80 bg-background px-3 text-xs font-medium text-foreground hover:bg-muted/70 transition-colors shadow-xs cursor-pointer select-none"
              >
                {viewMode === "recent" && <Clock size={13} className="text-primary" />}
                {viewMode === "ai" && <Bot size={13} className="text-primary" />}
                {viewMode === "project" && <FolderOpen size={13} className="text-primary" />}
                <span>
                  {viewMode === "recent" ? "按时间" : viewMode === "ai" ? "按 AI" : "按项目"}
                </span>
                <ChevronDown
                  size={13}
                  className={cn("text-muted-foreground transition-transform duration-150", dropdownOpen && "rotate-180")}
                />
              </button>

              {dropdownOpen && (
                <div className="absolute right-0 top-full mt-1.5 z-50 w-36 overflow-hidden rounded-xl border border-border/80 bg-popover p-1 shadow-xl animate-in fade-in zoom-in-95 duration-100">
                  <button
                    type="button"
                    onClick={() => {
                      handleViewModeChange("recent");
                      setDropdownOpen(false);
                    }}
                    className={cn(
                      "flex w-full items-center justify-between px-2.5 py-2 text-xs rounded-lg transition-colors cursor-pointer",
                      viewMode === "recent"
                        ? "bg-primary/10 text-primary font-semibold"
                        : "text-foreground hover:bg-muted"
                    )}
                  >
                    <div className="flex items-center gap-2">
                      <Clock size={14} className={viewMode === "recent" ? "text-primary" : "text-muted-foreground"} />
                      <span>按时间</span>
                    </div>
                    {viewMode === "recent" && <Check size={13} strokeWidth={2.5} />}
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      handleViewModeChange("ai");
                      setDropdownOpen(false);
                    }}
                    className={cn(
                      "flex w-full items-center justify-between px-2.5 py-2 text-xs rounded-lg transition-colors cursor-pointer",
                      viewMode === "ai"
                        ? "bg-primary/10 text-primary font-semibold"
                        : "text-foreground hover:bg-muted"
                    )}
                  >
                    <div className="flex items-center gap-2">
                      <Bot size={14} className={viewMode === "ai" ? "text-primary" : "text-muted-foreground"} />
                      <span>按 AI</span>
                    </div>
                    {viewMode === "ai" && <Check size={13} strokeWidth={2.5} />}
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      handleViewModeChange("project");
                      setDropdownOpen(false);
                    }}
                    className={cn(
                      "flex w-full items-center justify-between px-2.5 py-2 text-xs rounded-lg transition-colors cursor-pointer",
                      viewMode === "project"
                        ? "bg-primary/10 text-primary font-semibold"
                        : "text-foreground hover:bg-muted"
                    )}
                  >
                    <div className="flex items-center gap-2">
                      <FolderOpen size={14} className={viewMode === "project" ? "text-primary" : "text-muted-foreground"} />
                      <span>按项目</span>
                    </div>
                    {viewMode === "project" && <Check size={13} strokeWidth={2.5} />}
                  </button>
                </div>
              )}
            </div>
          </div>

          {/* 第二行：单行展示的二级筛选胶囊栏 */}
          {viewMode === "recent" && (
            <div className="nice-scrollbar -mx-1 flex gap-1.5 overflow-x-auto px-1 py-0.5" aria-label="按时间二级筛选">
              {recentFilters.map((filter) => {
                const active = recentFilterId === filter.id;
                return (
                  <button
                    key={filter.id}
                    type="button"
                    aria-pressed={active}
                    onClick={() => {
                      setRecentFilterId(filter.id);
                      setSelectedId(null);
                      setError("");
                    }}
                    className={cn(
                      "flex h-7 flex-shrink-0 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium transition-colors cursor-pointer",
                      active
                        ? "border-primary/40 bg-primary/10 text-primary font-semibold"
                        : "border-border/60 bg-transparent text-muted-foreground hover:bg-muted/60 hover:text-foreground"
                    )}
                  >
                    <span>{filter.label}</span>
                    <span className="tabular-nums opacity-60 text-[11px]">{filter.count}</span>
                  </button>
                );
              })}
            </div>
          )}

          {viewMode === "ai" && (
            <div className="nice-scrollbar -mx-1 flex gap-1.5 overflow-x-auto px-1 py-0.5" aria-label="按 AI 二级筛选">
              {aiFilters.map((filter) => {
                const active = aiFilterId === filter.id;
                return (
                  <button
                    key={filter.id}
                    type="button"
                    aria-pressed={active}
                    onClick={() => {
                      setAiFilterId(filter.id);
                      setSelectedId(null);
                      setError("");
                    }}
                    className={cn(
                      "flex h-7 flex-shrink-0 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium transition-colors cursor-pointer",
                      active
                        ? "border-primary/40 bg-primary/10 text-primary font-semibold"
                        : "border-border/60 bg-transparent text-muted-foreground hover:bg-muted/60 hover:text-foreground"
                    )}
                  >
                    {filter.id !== "all" && (
                      <span className="size-3.5 rounded-full overflow-hidden inline-flex items-center justify-center bg-muted/50 flex-shrink-0">
                        <AgentAvatar
                          agentId={filter.id}
                          avatar={filter.avatar}
                          name={filter.label}
                          size={14}
                          imageClassName="w-full h-full object-cover"
                          textClassName="text-[8px]"
                        />
                      </span>
                    )}
                    <span className="max-w-28 truncate">{filter.label}</span>
                    <span className="tabular-nums opacity-60 text-[11px]">{filter.count}</span>
                  </button>
                );
              })}
            </div>
          )}

          {viewMode === "project" && (
            <div className="nice-scrollbar -mx-1 flex gap-1.5 overflow-x-auto px-1 py-0.5" aria-label="按项目二级筛选">
              {projectFilters.map((filter) => {
                const active = projectFilterId === filter.id;
                return (
                  <button
                    key={filter.id}
                    type="button"
                    aria-pressed={active}
                    onClick={() => {
                      setProjectFilterId(filter.id);
                      setSelectedId(null);
                      setError("");
                    }}
                    className={cn(
                      "flex h-7 flex-shrink-0 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium transition-colors cursor-pointer",
                      active
                        ? "border-primary/40 bg-primary/10 text-primary font-semibold"
                        : "border-border/60 bg-transparent text-muted-foreground hover:bg-muted/60 hover:text-foreground"
                    )}
                  >
                    {filter.id !== "all" && <FolderOpen size={12} />}
                    <span className="max-w-32 truncate">{filter.label}</span>
                    <span className="tabular-nums opacity-60 text-[11px]">{filter.count}</span>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        {/* Content list */}
        <div className="nice-scrollbar flex-1 overflow-y-auto px-2 py-3 sm:px-5">
          {displayedCount === 0 ? (
            <div className="flex h-full min-h-48 flex-col items-center justify-center text-center p-6">
              <Search className="mb-3 size-8 text-muted-foreground/40" />
              <p className="text-sm text-muted-foreground">
                {query ? "没有匹配的聊天记录" : "当前分类暂无聊天记录"}
              </p>
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  className="mt-3 text-xs text-primary hover:underline cursor-pointer"
                >
                  清空搜索条件
                </button>
              )}
            </div>
          ) : viewMode === "recent" ? (
            /* 1. 按时间：如果选择“全部”则按时间分组吸顶，选择特定时间胶囊（如今天/昨天）则直接呈现该时间段列表 */
            recentFilterId === "all" ? (
              <div className="space-y-4">
                {recentGroups.map((group) => (
                  <section key={group.id} aria-label={`${group.label}会话`}>
                    <div className="sticky top-0 z-10 -mx-2 mb-1.5 flex items-center gap-2 bg-popover/95 px-4 py-1 backdrop-blur-sm border-b border-border/30">
                      <Clock size={12} className="flex-shrink-0 text-primary/80" />
                      <span className="text-xs font-semibold text-foreground">{group.label}</span>
                      <span className="text-[11px] tabular-nums text-muted-foreground/75">({group.sessions.length})</span>
                    </div>
                    <div className="space-y-1">
                      {group.sessions.map((session) => renderSessionItem(session))}
                    </div>
                  </section>
                ))}
              </div>
            ) : (
              <div className="space-y-1">
                {recentFiltered.map((session) => renderSessionItem(session))}
              </div>
            )
          ) : viewMode === "ai" ? (
            /* 2. 按 AI：选“全部 AI”则按各 AI 分组呈现，选具体 AI（如淘宝AI）则直接呈现该 AI 对话 */
            aiFilterId === "all" ? (
              <div className="space-y-4">
                {aiGroups.map((group) => (
                  <section key={group.id} aria-label={`${group.name}会话`}>
                    <div className="sticky top-0 z-10 -mx-2 mb-1.5 flex items-center gap-2 bg-popover/95 px-4 py-1 backdrop-blur-sm border-b border-border/30">
                      <div className="size-4 rounded-full overflow-hidden flex-shrink-0 bg-muted/50 inline-flex items-center justify-center shadow-xs">
                        <AgentAvatar
                          agentId={group.id}
                          avatar={group.avatar}
                          name={group.name}
                          size={16}
                          imageClassName="w-full h-full object-cover"
                          textClassName="text-[8px]"
                        />
                      </div>
                      <span className="text-xs font-semibold text-foreground truncate max-w-48">{group.name}</span>
                      <span className="text-[11px] tabular-nums text-muted-foreground/75">({group.sessions.length})</span>
                    </div>
                    <div className="space-y-1">
                      {group.sessions.map((session) => renderSessionItem(session))}
                    </div>
                  </section>
                ))}
              </div>
            ) : (
              <div className="space-y-1">
                {aiFiltered.map((session) => renderSessionItem(session))}
              </div>
            )
          ) : (
            /* 3. 按项目：选“全部项目”则按各项目分组呈现，选具体项目（如猫岛）则直接呈现该项目会话 */
            projectFilterId === "all" ? (
              <div className="space-y-4">
                {projectGroups.map((project) => (
                  <section key={project.id} aria-label={`${project.label} 项目会话`}>
                    <div className="sticky top-0 z-10 -mx-2 mb-1.5 flex items-center gap-2 bg-popover/95 px-4 py-1 backdrop-blur-sm border-b border-border/30">
                      <FolderOpen size={12} className="flex-shrink-0 text-primary/80" />
                      <span className="min-w-0 truncate text-xs font-semibold text-foreground">{project.label}</span>
                      <span className="flex-shrink-0 text-[11px] tabular-nums text-muted-foreground/75">
                        ({project.sessions.length})
                      </span>
                      {project.path && (
                        <span className="min-w-0 truncate text-[11px] text-muted-foreground/70" title={project.path}>
                          {project.path}
                        </span>
                      )}
                    </div>
                    <div className="space-y-1">
                      {project.sessions.map((session) => renderSessionItem(session))}
                    </div>
                  </section>
                ))}
              </div>
            ) : (
              <div className="space-y-1">
                {projectFiltered.map((session) => renderSessionItem(session))}
              </div>
            )
          )}

          {viewMode !== "project" && extHasMore && (
            <div className="mt-3 flex justify-center pb-1">
              <button
                type="button"
                disabled={extLoading}
                onClick={() =>
                  void fetchExternalPage({
                    source: activeExternalSourceParam,
                    q: debouncedQuery,
                    offset: extItems.length,
                    append: true,
                  })
                }
                className="flex h-8 items-center gap-1.5 rounded-lg border border-border/70 bg-muted/30 px-4 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted/70 hover:text-foreground disabled:opacity-50 cursor-pointer"
              >
                {extLoading && <Loader2 size={12} className="animate-spin" />}
                <span>
                  {extLoading
                    ? "正在加载更多..."
                    : `加载更多（剩余 ${Math.max(0, extTotal - extItems.length)} 条）`}
                </span>
              </button>
            </div>
          )}
        </div>

        {/* Footer */}
        <footer className="flex min-h-14 items-center justify-between gap-3 border-t border-border/60 px-4 py-2.5 sm:px-6">
          <div className="min-w-0 text-xs text-muted-foreground">
            {sessionPendingDelete ? (
              <span className="block truncate text-destructive">
                删除“{sessionPendingDelete.name || "未命名会话"}”后无法恢复
              </span>
            ) : error ? (
              <span className="text-destructive">{error}</span>
            ) : selected ? (
              <span className="block truncate">已选择：{selected.name || "历史会话"}</span>
            ) : (
              "选择一条会话发送"
            )}
          </div>
          {sessionPendingDelete ? (
            <div className="flex flex-shrink-0 items-center gap-2">
              <button
                type="button"
                disabled={isDeleting}
                onClick={() => setSessionPendingDelete(null)}
                className="flex h-8.5 items-center justify-center rounded-lg border border-border px-3 text-xs font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50 cursor-pointer"
              >
                取消
              </button>
              <button
                type="button"
                disabled={isDeleting}
                onClick={() => void confirmDelete()}
                className="flex h-8.5 items-center gap-1.5 rounded-lg bg-destructive px-3 text-xs font-medium text-destructive-foreground transition-opacity hover:opacity-90 disabled:opacity-65 cursor-pointer"
              >
                {isDeleting && <Loader2 size={13} className="animate-spin" />}
                {isDeleting ? "正在删除" : "确认删除"}
              </button>
            </div>
          ) : (
            <button
              type="button"
              disabled={!selected || isSubmitting}
              onClick={() => selected && void submit(selected)}
              className={cn(
                "flex h-8.5 flex-shrink-0 items-center gap-1.5 rounded-lg px-3.5 text-xs font-medium transition-all",
                selected && !isSubmitting
                  ? "bg-primary text-primary-foreground hover:opacity-90 active:scale-[0.98] shadow-xs cursor-pointer"
                  : "cursor-not-allowed border border-border bg-muted text-muted-foreground opacity-65"
              )}
            >
              {isSubmitting ? <Loader2 size={13} className="animate-spin" /> : <Send size={13} />}
              {isSubmitting ? "正在加载" : "发送"}
            </button>
          )}
        </footer>
      </div>
    </div>
  );

  return createPortal(dialog, document.body);
}
