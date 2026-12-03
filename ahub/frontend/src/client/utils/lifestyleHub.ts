import type { AgentDefinition, Session } from "@shared/types";
import { useEdenStore } from "~/store/useEdenStore";
import { wsClient } from "~/utils/WebSocketClient";

export const LIFESTYLE_HUB_KEY = "life-steward";
export const LIFESTYLE_HUB_NAME = "生活大管家";
export const LIFESTYLE_CLUSTER_GROUP_KEY = "cluster_lifestyle_hub";

export interface LifestyleSubAgentMeta {
  key: string;
  defaultId: string;
  name: string;
  aliases: string[];
  subtitle: string;
  tag: string;
  avatar: string;
  isHub?: boolean;
}

/**
 * 官方预置的生活类子智能体矩阵定义。
 * 具备极高扩展性，后续新增（如饿了么AI、美团AI等）只需在此追加或后端动态返回即可。
 */
export const PRESET_LIFESTYLE_AGENTS: LifestyleSubAgentMeta[] = [
  {
    key: "life-steward",
    defaultId: "life-steward@eden.ai",
    name: "生活大管家",
    aliases: ["生活大管家", "life-steward", "生活管家"],
    subtitle: "全能统筹 · 跨平台比价与协同",
    tag: "",
    avatar: "/avatars/life-steward.png",
    isHub: true,
  },
  {
    key: "taobao-ai",
    defaultId: "taobao-ai@eden.ai",
    name: "淘宝AI",
    aliases: ["淘宝AI", "taobao-ai", "淘宝", "天猫AI", "盒马AI"],
    subtitle: "天猫电商 · 闪购外卖 · 盒马自营",
    tag: "电商外卖",
    avatar: "/avatars/taobao.png",
  },
  {
    key: "dingdong-ai",
    defaultId: "dingdong-ai@eden.ai",
    name: "叮咚买菜AI",
    aliases: ["叮咚买菜AI", "叮咚AI", "dingdong-ai", "叮咚买菜"],
    subtitle: "生鲜果蔬 · 极速前置仓 · 绿卡折扣",
    tag: "生鲜买菜",
    avatar: "/avatars/dingdong.png",
  },
  {
    key: "jd-ai",
    defaultId: "jd-ai@eden.ai",
    name: "京东AI",
    aliases: ["京东AI", "jd-ai", "京东", "京东商城"],
    subtitle: "自营正品 · 现货库存 · 物流派送",
    tag: "自营正品",
    avatar: "/avatars/jd.png",
  },
  {
    key: "meituan-ai",
    defaultId: "meituan-ai@eden.ai",
    name: "美团AI",
    aliases: ["美团AI", "meituan-ai", "美团"],
    subtitle: "本地生活 · 闪购到家 · 团购特惠",
    tag: "本地生活",
    avatar: "/avatars/meituan.png",
  },
  {
    key: "keep-ai",
    defaultId: "keep-ai@eden.ai",
    name: "Keep AI",
    aliases: ["Keep AI", "keep-ai", "Keep", "keep", "自由运动场", "运动健康", "体能管家"],
    subtitle: "运动健康 · 跑步骑行 · 课程动作",
    tag: "运动健康",
    avatar: "/avatars/keep.png",
  },
  {
    key: "wechat-ai",
    defaultId: "wechat-ai@eden.ai",
    name: "微信AI",
    aliases: ["微信AI", "wechat-ai", "微信", "wechat", "微信管家", "微信情报管家"],
    subtitle: "消息精读 · 公众号推文 · 待办提炼",
    tag: "社交情报",
    avatar: "/avatars/wechat.png",
  },
  {
    key: "fliggy",
    defaultId: "fliggy@eden.ai",
    name: "飞猪AI",
    aliases: ["飞猪AI", "fliggy", "flyai", "飞猪", "旅行管家", "飞猪旅行", "差旅出行"],
    subtitle: "特惠机票 · 酒店门票 · 差旅度假",
    tag: "商旅出行",
    avatar: "/avatars/fliggy.png",
  },
];

/**
 * 判断指定 agent 是否属于生活生态圈
 */
export function isLifestyleAgent(
  agentOrId?: AgentDefinition | string | null,
  name?: string,
  category?: string,
  metadata?: any
): boolean {
  if (!agentOrId && !name) return false;

  const rawId = typeof agentOrId === "string" ? agentOrId : agentOrId?.id || "";
  const rawName = (typeof agentOrId === "object" && agentOrId?.name) || name || "";
  const rawCat = (typeof agentOrId === "object" && agentOrId?.category) || category || "";
  const rawMeta = (typeof agentOrId === "object" && agentOrId?.metadata) || metadata || {};

  const idLower = rawId.toLowerCase();
  const nameLower = rawName.toLowerCase();
  const catLower = rawCat.toLowerCase();
  const clusterLower = String(rawMeta.cluster || rawMeta.lifestyle_hub || "").toLowerCase();

  if (catLower === "lifestyle" || clusterLower === "lifestyle" || rawMeta.is_lifestyle_hub) {
    return true;
  }

  return PRESET_LIFESTYLE_AGENTS.some((preset) => {
    if (preset.key && idLower.includes(preset.key)) return true;
    if (preset.defaultId && idLower.includes(preset.defaultId.toLowerCase())) return true;
    return preset.aliases.some(
      (alias) =>
        idLower.includes(alias.toLowerCase()) ||
        nameLower.includes(alias.toLowerCase()) ||
        nameLower === alias.toLowerCase()
    );
  });
}

/**
 * 判断指定 session 是否属于生活生态圈会话
 */
export function isLifestyleSession(
  session?: Session | null,
  agentsById?: Map<string, AgentDefinition>
): boolean {
  if (!session) return false;

  const rawAgentId =
    (session as any).agentId ||
    (session as any).metadata?.agent_ids?.[0] ||
    (session as any).metadata?.agentId;

  if (rawAgentId) {
    const agent = agentsById ? agentsById.get(rawAgentId) : undefined;
    if (isLifestyleAgent(agent || rawAgentId, session.name)) {
      return true;
    }
  }

  if (session.type === "direct") {
    if (isLifestyleAgent(rawAgentId, session.name)) return true;
  }

  // 检查群聊成员是否包含生活大管家或生活智能体
  const memberIds = (session as any).memberIds || [];
  if (Array.isArray(memberIds)) {
    for (const mid of memberIds) {
      if (mid && isLifestyleAgent(mid)) return true;
    }
  }

  // 检查名称
  return isLifestyleAgent(undefined, session.name);
}

/**
 * 获取生活类会话的聚类分组 Key，如果属于生活类返回统一 key
 */
export function getLifestyleGroupKey(
  session: Session,
  agentsById?: Map<string, AgentDefinition>
): string | null {
  if (isLifestyleSession(session, agentsById)) {
    return LIFESTYLE_CLUSTER_GROUP_KEY;
  }
  return null;
}

export interface LifestyleSubAgentItem {
  key: string;
  agentId: string;
  name: string;
  subtitle: string;
  tag: string;
  avatar: string;
  isHub: boolean;
  isActive: boolean;
  sessionId?: string;
  lastMessageSnippet?: string;
}

/**
 * 解析当前可用的所有生活子 AI，匹配已有会话并标记当前激活项
 */
export function getLifestyleSubAgents(
  agents: AgentDefinition[],
  sessions: Session[],
  activeSessionId: string | null
): LifestyleSubAgentItem[] {
  const currentSession = sessions.find((s) => s.id === activeSessionId);
  const currentAgentId = (currentSession as any)?.agentId || (currentSession as any)?.metadata?.agent_ids?.[0];
  const currentSessionName = currentSession?.name || "";

  // 1. 先构建系统已知或已配置的生活类智能体映射
  const agentMap = new Map<string, AgentDefinition>();
  for (const a of agents) {
    if (isLifestyleAgent(a)) {
      agentMap.set(a.id, a);
      agentMap.set(a.name, a);
    }
  }

  // 2. 将预置矩阵与真实 agents 合并
  const items: LifestyleSubAgentItem[] = [];
  const processedKeys = new Set<string>();

  for (const preset of PRESET_LIFESTYLE_AGENTS) {
    // 匹配真实存在的 AgentDefinition
    let matchedAgent: AgentDefinition | undefined;
    for (const a of agents) {
      if (
        a.id.toLowerCase().includes(preset.key) ||
        preset.aliases.some((al) => a.name.toLowerCase().includes(al.toLowerCase()))
      ) {
        matchedAgent = a;
        break;
      }
    }

    const effectiveId = matchedAgent?.id || preset.defaultId;
    const effectiveName = matchedAgent?.name || preset.name;
    const effectiveAvatar = matchedAgent?.avatar || preset.avatar;

    // 查找该子智能体在用户已有会话中的 session
    const existingSession = sessions.find((s) => {
      const sAgentId = (s as any).agentId || (s as any).metadata?.agent_ids?.[0];
      if (sAgentId && sAgentId === effectiveId) return true;
      if (s.name && (s.name === effectiveName || preset.aliases.includes(s.name))) {
        return s.type === "direct" || !s.type;
      }
      return false;
    });

    const isThisActive =
      (activeSessionId && existingSession?.id === activeSessionId) ||
      (currentAgentId && currentAgentId === effectiveId) ||
      (currentSessionName && (currentSessionName === effectiveName || preset.aliases.includes(currentSessionName)));

    items.push({
      key: preset.key,
      agentId: effectiveId,
      name: effectiveName,
      subtitle: preset.subtitle,
      tag: preset.tag,
      avatar: effectiveAvatar,
      isHub: Boolean(preset.isHub),
      isActive: Boolean(isThisActive),
      sessionId: existingSession?.id,
      lastMessageSnippet: existingSession?.lastMessage?.content,
    });
    processedKeys.add(preset.key);
  }

  // 3. 动态追加用户自定义添加的其他生活类 Agent（比如未来用户自己创建的）
  for (const a of agents) {
    if (!isLifestyleAgent(a)) continue;
    const already = items.some(
      (it) => it.agentId === a.id || it.name === a.name || it.key === a.id.split("@")[0]
    );
    if (!already) {
      const existingSession = sessions.find((s) => (s as any).agentId === a.id || s.name === a.name);
      const isThisActive =
        (activeSessionId && existingSession?.id === activeSessionId) || currentAgentId === a.id;

      items.push({
        key: a.id.split("@")[0],
        agentId: a.id,
        name: a.name,
        subtitle: a.description ? a.description.slice(0, 24) : "专业生活服务子智能体",
        tag: "生活子AI",
        avatar: a.avatar || "/avatars/life-steward.png",
        isHub: false,
        isActive: Boolean(isThisActive),
        sessionId: existingSession?.id,
        lastMessageSnippet: existingSession?.lastMessage?.content,
      });
    }
  }

  return items;
}

/**
 * 切换到指定的生活子 AI
 * 若已有会话直接进入，若没有会话自动创建乐观会话并向后端请求建联
 */
export function switchToLifestyleSubAgent(
  subAgent: LifestyleSubAgentItem,
  navigate?: (path: string) => void
): void {
  const store = useEdenStore.getState();
  const sessions = store.sessions || [];

  // 1. 若已有该子 AI 的会话，直接切换
  if (subAgent.sessionId) {
    store.setActiveSessionId(subAgent.sessionId);
    if (navigate) navigate("/chatroom");
    return;
  }

  // 2. 二次扫描是否存在同名或同 agentId 的会话
  const existing = sessions.find((s) => {
    const sAgentId = (s as any).agentId || (s as any).metadata?.agent_ids?.[0];
    if (sAgentId && sAgentId === subAgent.agentId) return true;
    if (s.name && s.name === subAgent.name && (s.type === "direct" || !s.type)) return true;
    return false;
  });

  if (existing) {
    store.setActiveSessionId(existing.id);
    if (navigate) navigate("/chatroom");
    return;
  }

  // 3. 创建乐观会话立即激活，并发送 WebSocket 建联指令
  const clientRequestId = `local-lifestyle-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const optimisticSession: Session = {
    id: clientRequestId,
    type: "direct",
    name: subAgent.name,
    avatar: subAgent.avatar,
    memberIds: [subAgent.agentId],
    memberCount: 1,
    createdAt: Date.now(),
    updatedAt: Date.now(),
    metadata: {
      agent_ids: [subAgent.agentId],
      agentId: subAgent.agentId,
      lifestyle_cluster: true,
      lifestyle_parent: LIFESTYLE_HUB_KEY,
      localPendingSession: true,
    },
  } as any;

  store.addSession(optimisticSession);
  store.setActiveSessionId(clientRequestId);

  // 15 秒超时清理保护
  window.setTimeout(() => {
    const state = useEdenStore.getState();
    const stillPending = state.sessions.some(
      (c) => c.id === clientRequestId && c.metadata?.localPendingSession === true
    );
    if (stillPending) {
      state.removeSession(clientRequestId);
      if (state.activeSessionId === clientRequestId) {
        const fallback = state.sessions.find((s) => s.id !== clientRequestId);
        state.setActiveSessionId(fallback ? fallback.id : null);
      }
    }
  }, 15000);

  // 发送创建会话消息
  wsClient.send({
    type: "create_session",
    data: {
      type: "direct",
      agentIds: [subAgent.agentId],
      clientRequestId,
    },
  });

  if (navigate) navigate("/chatroom");
}
