/**
 * agentOwnership.ts
 *
 * 方案B：在多人与多AI共聊的群聊场景中，为智能体附加所属用户标识
 * 格式：`AI名称 @所属人`（例如 `Adam @汤圆`，自己所属 AI 为 `Adam @我`）
 */

export interface AgentOwnershipInfo {
  baseName: string;
  ownerName: string | null;
  isMine: boolean;
  displayName: string; // 例如: "Adam @汤圆" 或 "Adam @我" 或 "Adam"
  mentionText: string; // 输入框 @ 提及插入文本，例如: "Adam @汤圆" 或 "Adam @我" 或 "Adam"
}

/**
 * 计算智能体在群聊中的归属展示名称与提及文本
 */
export function resolveAgentOwnership(
  agent: { name?: string; ownerUserId?: string; isMine?: boolean; type?: string; id?: string },
  sessionMembers: Array<{ id?: string; userId?: string; name?: string; displayName?: string; type?: string; isMine?: boolean }>,
  isGroupChat?: boolean
): AgentOwnershipInfo {
  const baseName = (agent.name || "智能体").trim();
  if (!isGroupChat) {
    return {
      baseName,
      ownerName: null,
      isMine: Boolean(agent.isMine),
      displayName: baseName,
      mentionText: baseName,
    };
  }

  // 检查是否处于多人/多智能体群聊场景（存在好友智能体，或有多个用户成员）
  const hasFriendAgent = sessionMembers.some(
    (m) => m.type === "agent" && m.isMine === false
  );
  const userMembers = sessionMembers.filter((m) => m.type === "user");
  const isMultiPartyGroup = hasFriendAgent || userMembers.length > 1;

  if (!isMultiPartyGroup) {
    // 纯本地单机自建群，无需冗余标注 @我
    return {
      baseName,
      ownerName: null,
      isMine: true,
      displayName: baseName,
      mentionText: baseName,
    };
  }

  // 智能体归属于当前用户（我）
  if (agent.isMine) {
    return {
      baseName,
      ownerName: "我",
      isMine: true,
      displayName: `${baseName} @我`,
      mentionText: `${baseName} @我`,
    };
  }

  // 智能体归属于好友
  let ownerName: string | null = null;
  if (agent.ownerUserId) {
    const ownerMember = userMembers.find((u) => (u.id || (u as any).userId) === agent.ownerUserId);
    if (ownerMember) {
      ownerName = ownerMember.displayName || ownerMember.name || null;
    }
  }

  if (!ownerName) {
    ownerName = "好友";
  }

  return {
    baseName,
    ownerName,
    isMine: false,
    displayName: `${baseName} @${ownerName}`,
    mentionText: `${baseName} @${ownerName}`,
  };
}
