import type { Session } from "@shared/types";

/**
 * 判断会话是否由秘书 AI（Chief of Staff）统筹调度
 */
export function isSecretarySession(session?: Session | null): boolean {
  if (!session) return false;
  const s = session as any;
  const agentId = String(s.agentId || "").toLowerCase();
  const name = String(s.name || "").trim();
  const memberIds: string[] = Array.isArray(s.metadata?.agent_ids) ? s.metadata.agent_ids : [];
  return (
    agentId === "eden" ||
    agentId.startsWith("eden@") ||
    name.toLowerCase() === "eden" ||
    Boolean(s.metadata?.is_primary) ||
    memberIds.some((id) => {
      const low = String(id || "").toLowerCase();
      return low === "eden" || low.startsWith("eden@") || low === "secretary@suhe.ai";
    }) ||
    agentId === "secretary@suhe.ai" ||
    name === "秘书" ||
    Boolean(s.metadata?.is_secretary)
  );
}

/**
 * 判断会话是否为支线会话，或派生了支线子任务的母会话
 */
export function isTaskRelatedSession(
  session?: Session | null,
  extraContext?: {
    hasChildTasks?: boolean;
    hasSubstantiveTaskMemo?: boolean;
  }
): boolean {
  if (!session) return Boolean(extraContext?.hasChildTasks || extraContext?.hasSubstantiveTaskMemo);
  const s = session as any;
  const isTaskSession = s.metadata?.is_task_session === true || Boolean(s.metadata?.parent_session_id);
  const hasChildTasks = Boolean(s.metadata?.has_child_tasks) || extraContext?.hasChildTasks === true;
  const hasTaskMemo = extraContext?.hasSubstantiveTaskMemo === true;
  return isTaskSession || hasChildTasks || hasTaskMemo || isSecretarySession(session);
}

/**
 * 获取聊天室级别的持久化插件配置 Scope Key
 * - 任务/支线会话：保持会话自身独立 Scope，避免被指派 Agent 的通用单聊全局覆盖
 * - 单聊：基于 Agent 唯一身份隔离 (e.g. "agent:alice")，同个 Agent 下新建/切换任何会话均保持插件配置不变
 * - 群聊：基于 群成员组合或固定群标识 隔离 (e.g. "group:alice,bob")
 */
export function getRoomScopeKey(session?: Session | null, fallbackId?: string): string {
  if (!session) return fallbackId || "default";

  // 支线/任务会话独立隔离，绝不能回退为 agent:claude-code 等普通单聊配置
  const isTaskSession =
    (session as any)?.metadata?.is_task_session === true ||
    Boolean((session as any)?.metadata?.parent_session_id);
  if (isTaskSession) {
    return `task_session:${session.id}`;
  }

  if (session.type === "direct") {
    const agentId = (session as any).agentId;
    if (agentId) return `agent:${agentId}`;
  }

  if (session.type === "group") {
    const members = (session as any).memberIds;
    if (Array.isArray(members) && members.length > 0) {
      const sorted = [...members].sort().join(",");
      return `group:${sorted}`;
    }
    const groupId = (session as any).groupId || (session as any).metadata?.groupId || session.id;
    return `group:${groupId}`;
  }

  return session.id || fallbackId || "default";
}

/**
 * 检查插件内容是否为系统自动生成的占位文本（未被写入真实业务内容）
 */
export function isSystemPlaceholderMemo(content?: string): boolean {
  if (!content || typeof content !== "string") return true;
  const str = content.trim();
  if (!str) return true;
  if (str.startsWith("（已挂载") || str.startsWith("（已挂载在当前聊天室")) return true;
  if (str.startsWith("【") && str.includes("当前已挂载在聊天室中")) return true;
  return false;
}

export interface RoomExtensionContext {
  hasChildTasks?: boolean;
  hasSubstantiveTaskMemo?: boolean;
  hasSubstantiveBlackboardMemo?: boolean;
}

/**
 * 解析当前可用的插件可见性映射（优先聊天室级 Key，回退单次会话 ID）
 */
export function resolveRoomExtensionMap(
  sessionExtensionVisibility: Record<string, Record<string, boolean>>,
  session?: Session | null,
  sessionId?: string,
  extraContext?: RoomExtensionContext
): Record<string, boolean> {
  if (!sessionExtensionVisibility) return {};

  const isTaskSession =
    (session as any)?.metadata?.is_task_session === true ||
    Boolean((session as any)?.metadata?.parent_session_id);

  const isSecretary = isSecretarySession(session);
  const hasChildTasks =
    Boolean((session as any)?.metadata?.has_child_tasks) ||
    extraContext?.hasChildTasks === true;
  const hasSubstantiveTaskMemo = extraContext?.hasSubstantiveTaskMemo === true;
  const hasSubstantiveBlackboard = extraContext?.hasSubstantiveBlackboardMemo === true;

  // 1. 服务端 session metadata 中持久化的插件挂载配置
  const metadataMounted = (session as any)?.metadata?.mounted_extensions;
  const baseMap: Record<string, boolean> = {};
  if (Array.isArray(metadataMounted) && metadataMounted.length > 0) {
    metadataMounted.forEach((extId: string) => {
      if (extId) baseMap[extId] = true;
    });
  }

  // 1.1 检查 session metadata 中是否已存有实质插件内容（数据驱动自动开启）
  const metaMemos = (session as any)?.metadata?.memos;
  if (metaMemos && typeof metaMemos === "object") {
    for (const [mId, mObj] of Object.entries(metaMemos)) {
      const c = (mObj as any)?.content;
      if (!isSystemPlaceholderMemo(c)) {
        baseMap[mId] = true;
      }
    }
  }

  // 支线任务会话、母会话（已派生子任务/秘书统筹/已有任务待办）天然挂载并启用「支线」插件
  if (isTaskSession || isSecretary || hasChildTasks || hasSubstantiveTaskMemo) {
    baseMap["eden.builtin.task"] = true;
  }
  if (isTaskSession || isSecretary || hasSubstantiveBlackboard) {
    baseMap["eden.builtin.blackboard"] = true;
  }

  const roomKey = getRoomScopeKey(session, sessionId);

  // 2. 检查本地持久化的可见性配置
  let savedConfig: Record<string, boolean> | undefined;
  if (sessionExtensionVisibility[roomKey]) {
    savedConfig = sessionExtensionVisibility[roomKey];
  } else if (sessionId && sessionExtensionVisibility[sessionId]) {
    savedConfig = sessionExtensionVisibility[sessionId];
  } else if (session?.type === "direct" && (session as any).agentId && !isTaskSession) {
    const directAgentId = (session as any).agentId;
    if (sessionExtensionVisibility[directAgentId]) {
      savedConfig = sessionExtensionVisibility[directAgentId];
    }
  }

  // 默认装载服务端挂载或有实质内容的插件
  const finalMap: Record<string, boolean> = { ...baseMap };

  // 用户在本地明确设置的显式开关（包括主动关闭 false）优先覆盖默认值
  if (savedConfig) {
    for (const [k, v] of Object.entries(savedConfig)) {
      if (typeof v === "boolean") {
        finalMap[k] = v;
      }
    }
  }

  // 核心保障：
  // 1) 专项任务会话绝对点亮「支线」插件
  if (isTaskSession) {
    finalMap["eden.builtin.task"] = true;
  }
  // 2) 秘书统筹会话或拥有派生子任务的母会话，只要用户没有显式关闭，默认始终常驻点亮「支线」
  if ((isSecretary || hasChildTasks || hasSubstantiveTaskMemo) && savedConfig?.["eden.builtin.task"] !== false) {
    finalMap["eden.builtin.task"] = true;
  }

  return finalMap;
}

