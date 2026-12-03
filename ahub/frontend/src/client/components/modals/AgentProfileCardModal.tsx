import React, { useState, useEffect, useMemo, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { AgentAvatar } from "@/components/common/AgentAvatar";
import { useEdenStore } from "~/store/useEdenStore";
import { wsClient } from "~/utils/WebSocketClient";
import { MessageSquare, ChevronRight, Pencil } from "lucide-react";
import type { AgentDefinition } from "@shared/types";
import { AgentSwitchModelDialog, resolveAgentDisplayModel } from "./AgentSwitchModelDialog";

interface AgentProfileCardModalProps {
  agentId: string | null;
  onClose: () => void;
  currentSessionId?: string;
}

export function AgentProfileCardModal({
  agentId,
  onClose,
  currentSessionId,
}: AgentProfileCardModalProps) {
  const navigate = useNavigate();
  const agents = useEdenStore((state) => state.agents);
  const moments = useEdenStore((state) => state.moments);
  const sessions = useEdenStore((state) => state.sessions);
  const setActiveSessionId = useEdenStore((state) => state.setActiveSessionId);

  const [agentLocalSkills, setAgentLocalSkills] = useState<any[]>([]);
  const [agentLocalMcps, setAgentLocalMcps] = useState<any[]>([]);
  const [walletBalance, setWalletBalance] = useState<number | null>(null);
  const [modelDialogOpen, setModelDialogOpen] = useState(false);

  const agent = useMemo<AgentDefinition | null>(() => {
    if (!agentId) return null;
    return (
      agents.find((a) => a.id === agentId || a.name === agentId) ||
      ({
        id: agentId,
        name: agentId,
        type: "builtin",
        role: "AI 助手",
      } as AgentDefinition)
    );
  }, [agentId, agents]);

  // 加载技能数据
  useEffect(() => {
    if (!agent?.id) return;
    let isMounted = true;
    fetch("/api/skills/local")
      .then((res) => res.json())
      .then((data) => {
        if (!isMounted) return;
        const groups = data.agents || [];
        const g = groups.find((x: any) => x.id === agent.id || x.name === agent.name);
        setAgentLocalSkills(g?.skills || []);
      })
      .catch(() => {});

    fetch("/api/mcps/local")
      .then((res) => res.json())
      .then((data) => {
        if (!isMounted) return;
        const groups = data.agents || [];
        const g = groups.find((x: any) => x.id === agent.id || x.name === agent.name);
        setAgentLocalMcps(g?.mcps || []);
      })
      .catch(() => {});

    const targetId = agent.id;
    fetch(`/api/agents/${encodeURIComponent(targetId)}/wallet?limit=1`)
      .then((res) => res.json())
      .then((data) => {
        if (!isMounted) return;
        setWalletBalance(data?.balance ?? 0);
      })
      .catch(() => {
        if (isMounted) setWalletBalance(0);
      });

    return () => {
      isMounted = false;
    };
  }, [agent?.id, agent?.name]);

  // 获取技能列表
  const skillsList = useMemo(() => {
    if (!agent) return [];
    const list: string[] = [];
    const seen = new Set<string>();

    if (Array.isArray(agentLocalSkills)) {
      agentLocalSkills.forEach((s) => {
        const name = typeof s === "string" ? s : s.name;
        if (name && !seen.has(name)) {
          seen.add(name);
          list.push(name);
        }
      });
    }
    const caps = Array.isArray(agent.capabilities) ? agent.capabilities : [];
    caps.forEach((c: any) => {
      const name = typeof c === "string" ? c : c?.name;
      if (name && !seen.has(name)) {
        seen.add(name);
        list.push(name);
      }
    });
    const metaSkills = (agent.metadata?.skills || agent.metadata?.builtinSkills || []) as any[];
    metaSkills.forEach((s: any) => {
      const name = typeof s === "string" ? s : s?.name;
      if (name && !seen.has(name)) {
        seen.add(name);
        list.push(name);
      }
    });
    return list;
  }, [agent, agentLocalSkills]);

  // 获取 MCP 列表
  const mcpsList = useMemo(() => {
    if (!agent) return [];
    const list: string[] = [];
    const seen = new Set<string>();

    (agentLocalMcps || []).forEach((m: any) => {
      const name = m.name || m.id;
      if (name && !seen.has(name)) {
        seen.add(name);
        list.push(name);
      }
    });
    if (agent.metadata?.mcp) {
      const name = agent.metadata.mcp.name || agent.name;
      if (name && !seen.has(name)) {
        seen.add(name);
        list.push(name);
      }
    }
    return list;
  }, [agent, agentLocalMcps]);

  // 获取朋友圈动态
  const agentMoments = useMemo(() => {
    if (!agent) return [];
    return moments.filter(
      (m) =>
        m.authorType !== "user" &&
        (m.agentId === agent.id || m.metadata?.agentId === agent.id)
    );
  }, [agent, moments]);

  const momentImages = useMemo(() => {
    const list: string[] = [];
    for (const m of agentMoments) {
      if (Array.isArray(m.images)) {
        for (const img of m.images) {
          if (img && typeof img === "string") list.push(img);
        }
      }
      if (m.metadata?.images && Array.isArray(m.metadata.images)) {
        for (const img of m.metadata.images) {
          if (img && typeof img === "string") list.push(img);
        }
      }
    }
    return list.slice(0, 4);
  }, [agentMoments]);

  const latestMomentText = useMemo(() => {
    if (!agentMoments.length) return "";
    const latest = agentMoments[0];
    return (latest.content || "").replace(/#.*$/gm, "").replace(/\n/g, " ").trim();
  }, [agentMoments]);

  const agentAddedDate = useMemo(() => {
    if (!agent) return "2026/09/26";
    const ts = agent.createdAt || agent.metadata?.createdAt || agent.metadata?.created_at;
    if (ts) {
      try {
        const d = new Date(ts);
        if (!isNaN(d.getTime())) {
          const y = d.getFullYear();
          const m = String(d.getMonth() + 1).padStart(2, "0");
          const day = String(d.getDate()).padStart(2, "0");
          return `${y}/${m}/${day}`;
        }
      } catch {}
    }
    return "2026/09/26";
  }, [agent]);

  // 点击发消息
  const handleSendMessage = useCallback(() => {
    if (!agent) return;
    onClose();

    const agentId = agent.id;
    const agentName = agent.name || "";
    const agentAvatar = agent.avatar || "🤖";
    const normalizedAgentId = (agentId || "").toLowerCase();
    const prefixId = normalizedAgentId.split("@")[0];

    const matchesTargetAgent = (id: any) => {
      if (!id) return false;
      const low = String(id).trim().toLowerCase();
      if (low === normalizedAgentId) return true;
      if (prefixId && low.split("@")[0] === prefixId) return true;
      return false;
    };

    // 检查是否已有单聊（支持精确 ID、无域名别名、metadata 以及名称兜底匹配）
    const existingSession = sessions.find((s) => {
      const memberIds = (s.memberIds || []).filter(
        (id: string) => id && id !== "ws-bridge" && id !== "user_bridge"
      );
      if (memberIds.length > 1) return false;

      if (s.agentId && matchesTargetAgent(s.agentId)) return true;
      if (memberIds.length === 1 && matchesTargetAgent(memberIds[0])) return true;
      if (s.metadata?.agentId && matchesTargetAgent(s.metadata.agentId)) return true;
      if (Array.isArray(s.metadata?.agent_ids)) {
        const metaList = s.metadata.agent_ids.filter(
          (id: string) => id && id !== "ws-bridge" && id !== "user_bridge"
        );
        if (metaList.length === 1 && matchesTargetAgent(metaList[0])) return true;
      }

      if (
        agentName &&
        s.name &&
        s.name.trim().toLowerCase() === agentName.trim().toLowerCase() &&
        (s.type === "direct" || memberIds.length <= 1)
      ) {
        return true;
      }

      return false;
    });

    if (existingSession) {
      if (existingSession.id !== currentSessionId) {
        setActiveSessionId(existingSession.id);
      }
      return;
    }

    const clientRequestId = `local-opt-session-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    const optimisticSession = {
      id: clientRequestId,
      type: "direct" as const,
      name: agentName || "AI 智能体",
      avatar: agentAvatar,
      agentId: agent.id,
      agentName: agentName,
      memberIds: [agent.id],
      memberCount: 1,
      createdAt: Date.now(),
      updatedAt: Date.now(),
      metadata: {
        agent_ids: [agent.id],
        localPendingSession: true,
      },
    };

    useEdenStore.getState().addSession(optimisticSession);
    setActiveSessionId(clientRequestId);

    window.setTimeout(() => {
      const state = useEdenStore.getState();
      const stillPending = state.sessions.some(
        (candidate) =>
          candidate.id === clientRequestId &&
          candidate.metadata?.localPendingSession === true
      );
      if (stillPending) {
        state.removeSession(clientRequestId);
      }
    }, 15000);

    wsClient.send({
      type: "create_session",
      data: {
        type: "direct",
        agentIds: [agent.id],
        clientRequestId,
      },
    });
  }, [agent, currentSessionId, onClose, sessions, setActiveSessionId]);

  // 运行状态与方式
  const isCloud = agent?.category === "cloud" || agent?.category === "web" || agent?.type === "web";
  const runModeText = isCloud ? "云端模式" : "本地模式";

  const getStatusDotColor = () => {
    if (agent?.status === "not_installed" || agent?.status === "unconfigured") return "bg-amber-500";
    return "bg-emerald-500";
  };

  const getStatusLabel = () => {
    if (agent?.status === "not_installed") return "待激活";
    if (agent?.status === "unconfigured") return "待配置";
    return "运行中";
  };

  if (!agentId || !agent) return null;

  return (
    <>
      <div
        className="fixed inset-0 z-[100] flex items-center justify-center p-4 bg-transparent select-none animate-in fade-in duration-100"
        onClick={() => {
          if (!modelDialogOpen) onClose();
        }}
      >
        {/* 缩略版资料卡容器（带高级毛玻璃、精致阴影、无遮罩，完美自适应亮/暗主题） */}
        <div
          className="w-full max-w-[420px] rounded-2xl bg-white/95 dark:bg-[#1e1f23]/95 backdrop-blur-2xl border border-black/10 dark:border-white/10 shadow-[0_20px_60px_-15px_rgba(0,0,0,0.15)] dark:shadow-[0_20px_60px_-15px_rgba(0,0,0,0.6)] p-6 text-xs text-slate-800 dark:text-zinc-200 cursor-default transition-all animate-in zoom-in-95 duration-150"
          onClick={(e) => e.stopPropagation()}
        >
          {/* 顶部：头像 + 名称/状态 + 发消息按钮 */}
          <div className="flex items-center justify-between pb-5 border-b border-black/[0.06] dark:border-white/[0.08]">
            <div className="flex items-center gap-3.5 min-w-0">
              {/* 头像 */}
              <div className="size-14 rounded-xl overflow-hidden bg-black/[0.03] dark:bg-white/[0.05] border border-black/[0.06] dark:border-white/[0.08] flex items-center justify-center shrink-0">
                <AgentAvatar
                  agentId={agent.id}
                  agentType={agent.type}
                  avatar={agent.avatar}
                  name={agent.name}
                  url={agent.metadata?.url || agent.url}
                  size={56}
                  imageClassName="w-full h-full object-contain p-1"
                  textClassName="text-2xl"
                />
              </div>

              {/* 名称与状态 */}
              <div className="min-w-0">
                <h3 className="text-base font-bold text-slate-900 dark:text-white truncate">{agent.name}</h3>
                <div className="flex items-center gap-1.5 mt-1 text-xs text-slate-500 dark:text-zinc-400">
                  <span>智能体</span>
                  <span className="opacity-50">·</span>
                  <span className={`size-2 rounded-full ${getStatusDotColor()}`} />
                  <span className="text-emerald-600 dark:text-emerald-400 font-medium">{getStatusLabel()}</span>
                </div>
              </div>
            </div>

            {/* 发消息按钮 */}
            <button
              type="button"
              onClick={handleSendMessage}
              className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-black/[0.04] hover:bg-black/[0.08] dark:bg-white/[0.08] dark:hover:bg-white/[0.12] text-slate-800 dark:text-zinc-100 border border-black/[0.08] dark:border-white/[0.1] hover:border-black/20 dark:hover:border-white/20 transition-all cursor-pointer font-medium text-xs shadow-2xs hover:shadow-xs active:scale-95"
            >
              <MessageSquare className="size-3.5" />
              <span>发消息</span>
            </button>
          </div>

          {/* 智能体资料字段区域 */}
          <div className="py-4 space-y-3.5">
            {/* 名称 */}
            <div className="flex items-center">
              <span className="w-20 text-slate-500 dark:text-zinc-400 shrink-0">名称</span>
              <span className="text-slate-800 dark:text-zinc-100 font-semibold truncate">{agent.name}</span>
            </div>

            {/* 运行方式 */}
            <div className="flex items-center">
              <span className="w-20 text-slate-500 dark:text-zinc-400 shrink-0">运行方式</span>
              <span className="text-slate-800 dark:text-zinc-100 font-semibold">{runModeText}</span>
            </div>

            {/* 模型 */}
            <div
              onClick={() => setModelDialogOpen(true)}
              className="flex items-center group/field min-h-6 cursor-pointer -mx-1 px-1 py-0.5 rounded-md hover:bg-black/[0.03] dark:hover:bg-white/[0.04] transition-colors"
              title="点击切换模型"
            >
              <span className="w-20 text-slate-500 dark:text-zinc-400 shrink-0">模型</span>
              <div className="flex items-center gap-2 flex-1 min-w-0">
                <span className="text-slate-800 dark:text-zinc-100 font-semibold truncate">
                  {resolveAgentDisplayModel(agent)}
                </span>
                <span className="opacity-0 group-hover/field:opacity-100 transition-opacity p-0.5 text-slate-400 dark:text-zinc-500 group-hover/field:text-primary">
                  <Pencil className="size-3.5" />
                </span>
              </div>
            </div>

            {/* 专长描述 */}
            <div className="flex items-start">
              <span className="w-20 text-slate-500 dark:text-zinc-400 shrink-0 pt-0.5">专长描述</span>
              <span className="text-slate-700 dark:text-zinc-300 leading-relaxed line-clamp-3">
                {agent.specialty || agent.description || "暂无描述信息"}
              </span>
            </div>

            {/* skill */}
            <div
              onClick={() => {
                onClose();
                navigate(`/agents?id=${encodeURIComponent(agent.id)}&sub=skills`);
              }}
              className="flex items-start cursor-pointer group/item -mx-1 px-1 py-0.5 rounded-md hover:bg-black/[0.03] dark:hover:bg-white/[0.04] transition-colors"
              title="进入 Skill 技能管理"
            >
              <span className="w-20 text-slate-500 dark:text-zinc-400 shrink-0 pt-0.5">skill</span>
              <div className="flex flex-wrap items-center gap-1.5 flex-1 min-w-0">
                {skillsList.length > 0 ? (
                  <>
                    {skillsList.slice(0, 4).map((skill, idx) => (
                      <span
                        key={idx}
                        className="px-2 py-0.5 rounded-md bg-black/[0.04] dark:bg-white/[0.06] text-slate-700 dark:text-zinc-200 border border-black/[0.06] dark:border-white/[0.08] text-[11px] max-w-[120px] truncate"
                      >
                        {skill}
                      </span>
                    ))}
                    {skillsList.length > 4 && (
                      <span className="text-[11px] text-slate-500 dark:text-zinc-400">
                        +{skillsList.length - 4}
                      </span>
                    )}
                  </>
                ) : (
                  <span className="text-slate-400 dark:text-zinc-500 text-xs">未配置</span>
                )}
              </div>
            </div>

            {/* mcp */}
            <div
              onClick={() => {
                onClose();
                navigate(`/agents?id=${encodeURIComponent(agent.id)}&sub=mcp`);
              }}
              className="flex items-start cursor-pointer group/item -mx-1 px-1 py-0.5 rounded-md hover:bg-black/[0.03] dark:hover:bg-white/[0.04] transition-colors"
              title="进入 MCP 工具管理"
            >
              <span className="w-20 text-slate-500 dark:text-zinc-400 shrink-0 pt-0.5">mcp</span>
              <div className="flex flex-wrap items-center gap-1.5 flex-1 min-w-0">
                {mcpsList.length > 0 ? (
                  <>
                    {mcpsList.slice(0, 4).map((mcp, idx) => (
                      <span
                        key={idx}
                        className="px-2 py-0.5 rounded-md bg-black/[0.04] dark:bg-white/[0.06] text-slate-700 dark:text-zinc-200 border border-black/[0.06] dark:border-white/[0.08] text-[11px] max-w-[120px] truncate"
                      >
                        {mcp}
                      </span>
                    ))}
                    {mcpsList.length > 4 && (
                      <span className="text-[11px] text-slate-500 dark:text-zinc-400">
                        +{mcpsList.length - 4}
                      </span>
                    )}
                  </>
                ) : (
                  <span className="text-slate-400 dark:text-zinc-500 text-xs">未配置</span>
                )}
              </div>
            </div>

            {/* Token钱包 */}
            <div
              onClick={() => {
                onClose();
                navigate(`/agents?id=${encodeURIComponent(agent.id)}&sub=wallet`);
              }}
              className="flex items-center cursor-pointer group/item -mx-1 px-1 py-0.5 rounded-md hover:bg-black/[0.03] dark:hover:bg-white/[0.04] transition-colors"
              title="查看 Token 钱包"
            >
              <span className="w-20 text-slate-500 dark:text-zinc-400 shrink-0">Token钱包</span>
              <span className="text-slate-800 dark:text-zinc-100 font-semibold">
                {walletBalance ?? 0} Token
              </span>
            </div>
          </div>

          {/* 分割线 */}
          <div className="h-px w-full bg-black/[0.06] dark:border-white/[0.08] my-1" />

          {/* 朋友圈入口 */}
          <div
            onClick={() => {
              onClose();
              navigate("/timeline?subView=moments");
            }}
            className="flex items-center justify-between py-2.5 -mx-1 px-1 rounded-md hover:bg-black/[0.03] dark:hover:bg-white/[0.04] transition-colors cursor-pointer group"
          >
            <span className="w-20 text-slate-500 dark:text-zinc-400 shrink-0">朋友圈</span>
            <div className="flex-1 min-w-0 flex items-center justify-between pr-1">
              {momentImages.length > 0 ? (
                <div className="flex items-center gap-1.5 overflow-hidden">
                  {momentImages.map((src, idx) => (
                    <img
                      key={idx}
                      src={src}
                      alt="动态"
                      className="size-7 rounded object-cover border border-black/[0.08] dark:border-white/[0.1]"
                    />
                  ))}
                </div>
              ) : latestMomentText ? (
                <span className="text-xs text-slate-500 dark:text-zinc-400 truncate max-w-[200px]">
                  {latestMomentText}
                </span>
              ) : (
                <span className="text-xs text-slate-400 dark:text-zinc-500">暂无动态</span>
              )}
              <ChevronRight className="size-4 text-slate-400 dark:text-zinc-500 group-hover:text-slate-700 dark:group-hover:text-zinc-200 transition-transform group-hover:translate-x-0.5 shrink-0" />
            </div>
          </div>

          {/* 分割线 */}
          <div className="h-px w-full bg-black/[0.06] dark:border-white/[0.08] my-1" />

          {/* 添加时间 */}
          <div className="flex items-center pt-2.5">
            <span className="w-20 text-slate-500 dark:text-zinc-400 shrink-0">添加时间</span>
            <span className="text-slate-800 dark:text-zinc-100 font-semibold">{agentAddedDate}</span>
          </div>
        </div>
      </div>

      {agent && (
        <AgentSwitchModelDialog
          open={modelDialogOpen}
          onOpenChange={setModelDialogOpen}
          agent={agent}
        />
      )}
    </>
  );
}
