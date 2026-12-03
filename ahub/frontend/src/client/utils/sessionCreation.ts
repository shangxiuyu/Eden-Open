import type { Message, Session } from "@shared/types";

export function isSessionBlank(session: Session | undefined, messages: readonly Message[]): boolean {
  return (
    session !== undefined &&
    session.metadata?.localPendingSession !== true &&
    messages.length === 0 &&
    !session.lastMessage
  );
}

export function getSessionEffectiveAgentId(session: Session | undefined): string {
  if (!session) return "";
  const raw =
    (session as any).agentId ||
    (session as any).metadata?.agent_ids?.[0] ||
    (session as any).metadata?.agentId ||
    "";
  return typeof raw === "string" ? raw.trim() : "";
}

export function isTaskSubSession(session: Session | undefined): boolean {
  if (!session) return false;
  const meta = (session as any).metadata;
  return Boolean(meta?.is_task_session || meta?.parent_session_id);
}

export function hasSameSessionScope(candidate: Session, source: Session): boolean {
  if (candidate.type !== source.type) return false;

  // 支线子任务会话（is_task_session / parent_session_id）与普通主会话隔离，绝不能混入主对话或被当作空白主会话复用
  if (isTaskSubSession(candidate) !== isTaskSubSession(source)) return false;
  if (isTaskSubSession(candidate) && isTaskSubSession(source)) {
    return candidate.id === source.id;
  }

  const candidateAgentId = getSessionEffectiveAgentId(candidate);
  const sourceAgentId = getSessionEffectiveAgentId(source);

  if (candidate.type === "direct" && source.type === "direct") {
    // 1. 若双方都能识别出明确的 agentId，则必须完全一致，绝不能跨智能体串会话
    if (candidateAgentId && sourceAgentId) {
      return candidateAgentId === sourceAgentId;
    }
    // 2. 若一方有明确 agentId 而另一方没有，绝非同一个 Scope
    if (candidateAgentId || sourceAgentId) {
      return false;
    }
    // 3. 兜底保护：若双方均缺失 agentId，必须保证名称一致且非空，严禁空对空匹配
    if (candidate.name && source.name) {
      return candidate.name.trim() === source.name.trim();
    }
    return false;
  }

  if (candidate.type === "group" && source.type === "group") {
    const candidateMembers = (candidate.memberIds && candidate.memberIds.length > 0)
      ? candidate.memberIds
      : ((candidate as any).metadata?.agent_ids || []);
    const sourceMembers = (source.memberIds && source.memberIds.length > 0)
      ? source.memberIds
      : ((source as any).metadata?.agent_ids || []);

    if (candidateMembers.length === 0 && sourceMembers.length === 0) {
      return Boolean(candidate.name && source.name && candidate.name.trim() === source.name.trim());
    }

    return (
      candidateMembers.length === sourceMembers.length &&
      candidateMembers.every((memberId: string) => sourceMembers.includes(memberId))
    );
  }

  return false;
}

export function findBlankSession(
  sessions: readonly Session[],
  messagesBySessionId: ReadonlyMap<string, readonly Message[]>,
  source: Session
): Session | undefined {
  return sessions.find((candidate) =>
    hasSameSessionScope(candidate, source) &&
    isSessionBlank(candidate, messagesBySessionId.get(candidate.id) || [])
  );
}

