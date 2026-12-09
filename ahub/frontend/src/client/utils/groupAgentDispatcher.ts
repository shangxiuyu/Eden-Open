/**
 * groupAgentDispatcher.ts
 *
 * 处理云端群聊 (grp_) 消息的目标智能体匹配与后台自动派发
 * 支持：
 * 1. 精准识别带宿主归属的艾特（如 @Adam @汤圆、@Adam@汤圆、@Adam @我）
 * 2. 基础名称艾特（如 @eve）与全员艾特（如 @所有人、@all）
 * 3. 前后台一致的智能体唤醒与去重派发（实现“好友不点开群页面也能由其 AI 自动回复”）
 */

import { wsClient } from "~/utils/WebSocketClient";
import { groupsAPI } from "~/services/api/groups";
import { useEdenStore } from "~/store/useEdenStore";
import { useAuthStore } from "~/store/authStore";
import { resolveAgentOwnership } from "~/utils/agentOwnership";
import { getDefaultUserAvatar } from "~/constants/userAvatar";

const MENTION_BODY_CHAR = "a-zA-Z0-9_\\-\\u4e00-\\u9fa5";

export function containsExactMention(content: string, label?: string): boolean {
  const target = label?.trim();
  if (!target) return false;

  const escapedTarget = target.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return new RegExp(`@${escapedTarget}(?![${MENTION_BODY_CHAR}])`, "i").test(content);
}

/**
 * 获取某个智能体的所有有效宿主别名集合
 * 1. 若智能体归属于当前用户 (isMine === true)，宿主别名包括 "我" 以及当前登录用户的所有群内及个人别名（昵称、用户名、前缀等）
 * 2. 若智能体归属于好友，宿主别名包括好友在群内的显示名、昵称、备注名等
 */
export function getAgentOwnerAliases(agent: any, userMembers: any[]): string[] {
  const aliases = new Set<string>();
  const isMine = Boolean(agent.isMine);

  if (isMine) {
    aliases.add("我");
    try {
      const authUser = (useAuthStore as any)?.getState?.()?.user;
      if (authUser?.displayName) aliases.add(authUser.displayName);
      if (authUser?.name) aliases.add(authUser.name);
      if (authUser?.username) aliases.add(authUser.username);
      if (authUser?.nickname) aliases.add(authUser.nickname);
      if (authUser?.email) aliases.add(authUser.email.split("@")[0]);
    } catch (_) {}
  }

  const targetOwnerUserId = agent.ownerUserId;
  if (targetOwnerUserId) {
    const ownerUser = userMembers.find((u: any) => (u.id || u.userId) === targetOwnerUserId);
    if (ownerUser) {
      if (ownerUser.displayName) aliases.add(ownerUser.displayName);
      if (ownerUser.name) aliases.add(ownerUser.name);
      if (ownerUser.username) aliases.add(ownerUser.username);
      if (ownerUser.nickname) aliases.add(ownerUser.nickname);
      if (ownerUser.alias) aliases.add(ownerUser.alias);
    }
  }

  return Array.from(aliases).filter(Boolean);
}

/**
 * 判断云端群聊 (grp_) 消息是否应由当前用户的本地客户端触发 AI 执行
 * 核心原则：每个用户的客户端只负责驱动“归属于自己”的 AI 智能体，好友的智能体由好友客户端驱动
 * 方案B：支持精准识别带宿主归属的艾特（如 @Adam @汤圆、@Adam@汤圆、@Adam @我），彻底杜绝同名抢跑
 */
export function getTargetLocalAgentsForGroupMessage(
  content: string,
  sessionMembers: any[],
  sessionMessages: any[]
): { shouldTriggerLocal: boolean; targetAgentIds: string[] } {
  // 1. 群聊中真正归属于“当前用户（我）”的智能体列表
  const myAgents = sessionMembers.filter((m: any) => m.type === "agent" && m.isMine);
  if (myAgents.length === 0) {
    return { shouldTriggerLocal: false, targetAgentIds: [] };
  }

  // 2. 检查是否有全员 @ 提及
  const ALL_MENTION_ALIASES = ["所有ai", "所有人", "所有", "全部", "all", "everyone", "everybody"];
  const isMentionAll = ALL_MENTION_ALIASES.some((alias) => containsExactMention(content, alias));
  if (isMentionAll) {
    return { shouldTriggerLocal: true, targetAgentIds: myAgents.map((a: any) => a.id) };
  }

  const allAgentsInGroup = sessionMembers.filter((m: any) => m.type === "agent");
  const userMembers = sessionMembers.filter((m: any) => m.type === "user");

  // 3. 收集明确指明宿主归属的艾特（如 @Adam @汤圆，@Adam@汤圆，@Adam @我，@汤圆 @Adam）
  const matchedWithOwnership: any[] = [];
  const matchedBasicOnly: any[] = [];

  for (const agent of allAgentsInGroup) {
    const baseName = agent.name;
    const ownerAliases = getAgentOwnerAliases(agent, userMembers);

    let hasOwnershipMention = false;
    for (const ownerName of ownerAliases) {
      const withSpace1 = `${baseName} @${ownerName}`;
      const withoutSpace1 = `${baseName}@${ownerName}`;
      const withSpace2 = `${ownerName} @${baseName}`;
      const withoutSpace2 = `${ownerName}@${baseName}`;

      // 只要同时艾特了该智能体和其宿主名称，或者形成了明确复合艾特
      const bothMentioned = containsExactMention(content, baseName) && containsExactMention(content, ownerName);

      if (
        containsExactMention(content, withSpace1) ||
        containsExactMention(content, withoutSpace1) ||
        containsExactMention(content, withSpace2) ||
        containsExactMention(content, withoutSpace2) ||
        bothMentioned
      ) {
        hasOwnershipMention = true;
        break;
      }
    }

    if (hasOwnershipMention) {
      matchedWithOwnership.push(agent);
    } else if (containsExactMention(content, baseName)) {
      matchedBasicOnly.push(agent);
    }
  }

  // 若存在明确指名宿主归属的提及，以指名归属为准
  if (matchedWithOwnership.length > 0) {
    const myTargets = matchedWithOwnership.filter((m: any) => m.isMine);
    if (myTargets.length > 0) {
      return { shouldTriggerLocal: true, targetAgentIds: myTargets.map((a: any) => a.id) };
    }
    // 明确艾特了好友的智能体（例如 @Adam @好友），本地绝对不触发！
    return { shouldTriggerLocal: false, targetAgentIds: [] };
  }

  // 若只有基础名称匹配（例如用户直接手敲了 @Adam）
  if (matchedBasicOnly.length > 0) {
    // 检查内容中是否额外艾特了好友的名字（例如 "@Adam @好友" 中间被其他字符隔开但两者都存在）
    for (const agent of matchedBasicOnly) {
      if (!agent.isMine) {
        const friendAliases = getAgentOwnerAliases(agent, userMembers);
        if (friendAliases.some((alias) => containsExactMention(content, alias))) {
          return { shouldTriggerLocal: false, targetAgentIds: [] };
        }
      }
    }

    const myMentioned = matchedBasicOnly.filter((m: any) => m.isMine);
    const friendMentioned = matchedBasicOnly.filter((m: any) => !m.isMine);

    if (myMentioned.length > 0) {
      const friendNames = new Set(
        friendMentioned.map((m: any) => String(m.name || "").trim().toLowerCase()).filter(Boolean)
      );
      const unambiguousMine = myMentioned.filter(
        (m: any) => !friendNames.has(String(m.name || "").trim().toLowerCase())
      );
      if (unambiguousMine.length > 0) {
        return { shouldTriggerLocal: true, targetAgentIds: unambiguousMine.map((a: any) => a.id) };
      }
      // 真正存在同名重名智能体（既有我的 Eden，又有好友的 Eden）
      const myOwnerAliases = getAgentOwnerAliases(myMentioned[0], userMembers);
      if (myOwnerAliases.some((alias) => containsExactMention(content, alias))) {
        return { shouldTriggerLocal: true, targetAgentIds: myMentioned.map((a: any) => a.id) };
      }
      // 在好友发起的群聊中未指定归属时，保护性由宿主处理，本地不抢跑
      return { shouldTriggerLocal: false, targetAgentIds: [] };
    }

    // 匹配到的全部是好友的智能体，本地绝对不触发
    return { shouldTriggerLocal: false, targetAgentIds: [] };
  }

  // 4. 若未明确提及具体 AI 名称，但显式艾特了宿主昵称（如好友直接打 "@tangyuan 你在么" 或 "@tangyuan 1"）
  const myOwnerAliases = getAgentOwnerAliases(myAgents[0], userMembers);
  const mentionsMe = myOwnerAliases.some((alias) => containsExactMention(content, alias));
  if (mentionsMe) {
    return { shouldTriggerLocal: true, targetAgentIds: [myAgents[0].id] };
  }

  // 若显式艾特了群内其他人类好友的昵称（例如针对其他好友发问），本地绝对不抢跑
  const otherUsers = userMembers.filter(
    (u: any) => (u.id || u.userId) !== myAgents[0].ownerUserId && (u.name || u.displayName)
  );
  const mentionsOtherHuman = otherUsers.some((u: any) => {
    return (
      (u.displayName && containsExactMention(content, u.displayName)) ||
      (u.name && containsExactMention(content, u.name)) ||
      (u.alias && containsExactMention(content, u.alias))
    );
  });
  if (mentionsOtherHuman) {
    return { shouldTriggerLocal: false, targetAgentIds: [] };
  }

  // 5. 无明确 @ 提及：依据群聊上下文流转规则
  // 查找上一个回复的 AI
  const previousAgentMessage = [...sessionMessages]
    .reverse()
    .find((message: any) => !message.isUser && message.sender !== "user" && message.senderId !== "WebUser");

  if (previousAgentMessage) {
    const prevAgentId = previousAgentMessage.senderId || previousAgentMessage.sender;
    const prevAgentName = previousAgentMessage.senderName;
    const prevAgentMember = sessionMembers.find(
      (m: any) => m.type === "agent" && (m.id === prevAgentId || m.name === prevAgentName)
    );
    if (prevAgentMember) {
      if (prevAgentMember.isMine) {
        return { shouldTriggerLocal: true, targetAgentIds: [prevAgentMember.id] };
      } else {
        return { shouldTriggerLocal: false, targetAgentIds: [] };
      }
    }
  }

  // 5. 首轮对话且无艾特：由群内首位 AI 接单
  const firstAgent = sessionMembers.find((m: any) => m.type === "agent");
  if (firstAgent && firstAgent.isMine) {
    return { shouldTriggerLocal: true, targetAgentIds: [firstAgent.id] };
  }

  return { shouldTriggerLocal: false, targetAgentIds: [] };
}

// 全局已派发消息 ID 记录池（去重）
export const forwardedGroupMsgIds = new Set<string>();

export function recordForwardedGroupMsgId(id: string) {
  forwardedGroupMsgIds.add(id);
  // 保留最新的 1000 条，防止内存无限累积
  if (forwardedGroupMsgIds.size > 1000) {
    const firstVal = forwardedGroupMsgIds.values().next().value;
    if (firstVal !== undefined) forwardedGroupMsgIds.delete(firstVal);
  }
}

// 缓存每个群最后拉取检查的消息 ID
const lastCheckedMsgIdByGroup = new Map<string, string>();

let isDispatchingBackground = false;

/**
 * 遍历云端群列表，后台检查是否有新消息 @ 到了归属于本机的本地 AI
 * 即使好友不点开群页面，只要客户端在线，也会自动拉取并由本地 AI 自动回复
 */
export async function checkAndDispatchBackgroundGroupAgents(groups: any[]): Promise<void> {
  if (isDispatchingBackground) return;
  if (!Array.isArray(groups) || groups.length === 0) return;

  isDispatchingBackground = true;
  try {
    const currentUserId = (useAuthStore as any)?.getState()?.user?.id;
    if (!currentUserId) return;

    const allAgents = useEdenStore.getState().agents || [];

    for (const g of groups) {
      if (!g || !g.id) continue;
      const isCloudGroup = g.id.startsWith("grp_") || g.type === "group";
      if (!isCloudGroup) continue;

      const userList: any[] = g.users || [];
      const knownUserIds = new Set<string>(userList.map((u: any) => u.userId || u.id).filter(Boolean));
      const isUserIdentifier = (id: string) => (!id || typeof id !== "string" ? false : id.startsWith("u_") || knownUserIds.has(id));

      const rawAgents: any[] = g.agents || [];
      const memberIds: string[] = g.memberIds || [];
      const groupOwnerUserId = g.ownerUserId;

      // 构建归属于本地与好友的 agent 列表（按 agentId + ownerUserId 联合去重，支持两位好友各自拉入同名内置 AI）
      const agentMembers: any[] = [];
      const seenAgentKeys = new Set<string>();

      rawAgents.forEach((rawMeta: any) => {
        const aid = rawMeta?.agentId || rawMeta?.id;
        if (!aid || isUserIdentifier(aid)) return;
        const found = allAgents.find((ag: any) => ag.id === aid || ag.id.startsWith(aid) || aid.startsWith(ag.id));
        const effectiveOwnerUserId = rawMeta?.ownerUserId || (found ? currentUserId : groupOwnerUserId) || "";
        const isMine =
          rawMeta?.isMine !== undefined
            ? Boolean(rawMeta.isMine)
            : effectiveOwnerUserId
              ? effectiveOwnerUserId === currentUserId
              : Boolean(found);
        const key = `${aid}::${effectiveOwnerUserId || (isMine ? currentUserId : "other")}`;
        if (seenAgentKeys.has(key)) return;
        seenAgentKeys.add(key);

        agentMembers.push({
          id: (isMine && found?.id) || rawMeta?.agentId || rawMeta?.id || aid,
          name: (isMine && found?.name) || rawMeta?.name || aid,
          avatar: (isMine && found?.avatar) || rawMeta?.avatar,
          description: isMine ? "我的智能体" : "好友的智能体",
          type: "agent",
          ownerUserId: effectiveOwnerUserId || undefined,
          isMine,
        });
      });

      memberIds.forEach((mid: string) => {
        if (!mid || isUserIdentifier(mid)) return;
        if (rawAgents.some((a: any) => (a.agentId || a.id) === mid)) return;
        const found = allAgents.find((ag: any) => ag.id === mid || ag.id.startsWith(mid) || mid.startsWith(ag.id));
        if (!found) return;
        const key = `${found.id}::${currentUserId}`;
        if (seenAgentKeys.has(key)) return;
        seenAgentKeys.add(key);
        agentMembers.push({
          id: found.id,
          name: found.name || mid,
          avatar: found.avatar,
          description: "我的智能体",
          type: "agent",
          ownerUserId: currentUserId,
          isMine: true,
        });
      });

      const myAgents = agentMembers.filter((a) => a.isMine);
      // 当前用户在该群中没有任何属于自己的 AI，跳过
      if (myAgents.length === 0) continue;

      const hasUnread = typeof g.unreadCount === "number" && g.unreadCount > 0;
      const lastMsg = g.lastMessage;
      const lastMsgId = lastMsg?.id;
      const lastCheckedId = lastCheckedMsgIdByGroup.get(g.id);
      const isNewMessage = Boolean(lastMsgId && lastMsgId !== lastCheckedId);
      // 只要群最后一条消息来自其他用户且未被记录回复过，或者存在未读/新消息，均坚决拉取消息检查
      const lastMsgFromOther =
        lastMsg &&
        !lastMsg.isAi &&
        lastMsg.sender !== "agent" &&
        lastMsg.senderId !== currentUserId &&
        lastMsg.senderId !== "WebUser";

      if (!hasUnread && !isNewMessage && !lastMsgFromOther) continue;

      // 拉取该群全话题（含子话题）最新 50 条消息进行判定，避免漏掉子话题里的 @AI
      let msgs: any[] = [];
      try {
        msgs = await groupsAPI.fetchMessages(g.id, 50, null, "all");
      } catch (err) {
        console.debug("[groupAgentDispatcher] fetchMessages failed for", g.id, err);
        continue;
      }

      if (!Array.isArray(msgs) || msgs.length === 0) continue;

      const humanMembers = userList.map((u: any) => ({
        id: u.userId || u.id,
        name: u.displayName || u.name || "好友",
        avatar: u.avatar || getDefaultUserAvatar(u.userId || u.id),
        description: u.role === "owner" ? "群主" : "群成员",
        type: "user",
      }));

      const allMembersBeforeOwnership = [...humanMembers, ...agentMembers];
      const enrichedAgentMembers = agentMembers.map((agent) => {
        const ownership = resolveAgentOwnership(agent, allMembersBeforeOwnership, true);
        return {
          ...agent,
          ownership,
          displayName: ownership.displayName,
          mentionText: ownership.mentionText,
        };
      });

      const sessionMembers = [...humanMembers, ...enrichedAgentMembers];
      const activeUsers = userList.map((u: any) => ({
        id: u.userId || u.id,
        name: u.displayName || u.name || "群成员",
        role: u.role || "member",
      }));

      // 从前向后检查每一条消息，寻找需要本地 AI 响应且尚未被回复的最新待处理消息
      let dispatched = false;
      for (let i = 0; i < msgs.length; i++) {
        const cloudMsg = msgs[i];
        if (!cloudMsg || !cloudMsg.id) continue;

        const isFromOtherUser =
          !cloudMsg.isMine &&
          !cloudMsg.isAi &&
          cloudMsg.sender !== "agent" &&
          (cloudMsg as any).sender_type !== "agent" &&
          cloudMsg.senderId !== currentUserId &&
          cloudMsg.senderId !== "WebUser";

        if (isFromOtherUser && cloudMsg.content) {
          if (!forwardedGroupMsgIds.has(cloudMsg.id)) {
            const msgThreadId = cloudMsg.threadId || "default";
            const sameThreadHistory = msgs
              .slice(0, i)
              .filter((m) => (m?.threadId || "default") === msgThreadId);

            const { shouldTriggerLocal, targetAgentIds } = getTargetLocalAgentsForGroupMessage(
              cloudMsg.content,
              sessionMembers,
              sameThreadHistory
            );

            if (shouldTriggerLocal && targetAgentIds.length > 0) {
              const subsequentSameThread = msgs
                .slice(i + 1)
                .filter((m) => (m?.threadId || "default") === msgThreadId);

              // 逐个检查目标本地 AI 是否已回复，避免好友的 AI 先回后误把自己的 AI 静默掉
              const pendingTargetAgentIds = targetAgentIds.filter((tid) => {
                const targetAgentObj = myAgents.find((a) => a.id === tid);
                const alreadyReplied = subsequentSameThread.some((subsequent) => {
                  const isAgentMsg =
                    subsequent.isAi ||
                    subsequent.sender === "agent" ||
                    (subsequent as any).sender_type === "agent";
                  if (!isAgentMsg) return false;
                  const subOwner = subsequent.agentOwnerUserId || subsequent.extra?.agentOwnerUserId;
                  if (subOwner && subOwner !== currentUserId) return false;
                  return (
                    subsequent.senderId === tid ||
                    (targetAgentObj?.name && subsequent.senderName === targetAgentObj.name && (!subOwner || subOwner === currentUserId))
                  );
                });
                return !alreadyReplied;
              });

              const isRecent = Date.now() - (cloudMsg.timestamp || 0) < 600000;
              if (pendingTargetAgentIds.length > 0 && isRecent) {
                recordForwardedGroupMsgId(cloudMsg.id);
                const dispatchSessionId =
                  msgThreadId !== "default" ? `${g.id}::${msgThreadId}` : g.id;
                console.log("[groupAgentDispatcher] 🤖 后台自动触发本地 AI 回复群聊消息:", {
                  groupId: g.id,
                  threadId: msgThreadId,
                  msgId: cloudMsg.id,
                  sender: cloudMsg.senderName,
                  content: cloudMsg.content,
                  targets: pendingTargetAgentIds,
                });

                wsClient.sendMessage({
                  id: cloudMsg.id,
                  sessionId: dispatchSessionId,
                  senderName: cloudMsg.senderName || "好友",
                  content: cloudMsg.content,
                  agentIds: pendingTargetAgentIds,
                  users: activeUsers,
                } as any);

                useEdenStore.getState().setSessionRunningState?.(dispatchSessionId, pendingTargetAgentIds[0]);
                dispatched = true;
                break; // 本轮派发一条，保证顺序执行
              } else {
                recordForwardedGroupMsgId(cloudMsg.id);
              }
            }
          }
        }
      }

      // 仅当没有未派发的待处理消息，或者群里最后一条消息已经存在 AI 回复时，才记录当前群的检查水位线
      const lastMsgInHistory = msgs[msgs.length - 1];
      const lastMsgHasAi =
        lastMsgInHistory &&
        (lastMsgInHistory.isAi ||
          lastMsgInHistory.sender === "agent" ||
          (lastMsgInHistory as any).sender_type === "agent");

      if (lastMsgId && (!dispatched || lastMsgHasAi)) {
        lastCheckedMsgIdByGroup.set(g.id, lastMsgId);
      }
    }
  } catch (err) {
    console.debug("[groupAgentDispatcher] checkAndDispatchBackgroundGroupAgents error:", err);
  } finally {
    isDispatchingBackground = false;
  }
}
