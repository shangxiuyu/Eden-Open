import React from "react";
import type { Session } from "@shared/types";
import { Users } from "lucide-react";
import { AgentAvatar, resolveBrandIcon } from "@/components/common/AgentAvatar";
import { getDefaultUserAvatar } from "~/constants/userAvatar";

export interface GroupMemberInfo {
  id: string;
  name?: string;
  avatar?: string;
  type?: string;
}

export function AvatarImageOrText({
  agentId,
  agentType,
  avatar,
  name,
  url,
  size,
  imageClassName,
  textClassName,
}: {
  agentId?: string;
  agentType?: string;
  avatar?: string;
  name?: string;
  url?: unknown;
  size: number;
  imageClassName: string;
  textClassName: string;
}) {
  const isLargeBrandAvatar =
    size >= 32 && Boolean(resolveBrandIcon({ agentId, agentType, avatar, name, url }));
  const insetClassName = isLargeBrandAvatar ? "p-1" : undefined;

  return (
    <AgentAvatar
      agentId={agentId}
      agentType={agentType}
      avatar={avatar}
      name={name}
      url={url}
      size={size}
      imageClassName={`${imageClassName} ${insetClassName || ""}`}
      brandClassName={insetClassName}
      textClassName={textClassName}
    />
  );
}

export function AvatarTile({
  agentId,
  agentType,
  avatar,
  name,
  url,
  style,
  imageClassName = "object-contain p-0.5",
}: {
  agentId?: string;
  agentType?: string;
  avatar?: string;
  name?: string;
  url?: unknown;
  style?: React.CSSProperties;
  imageClassName?: string;
}) {
  const size = typeof style?.width === "number" ? style.width : 38;
  return (
    <div
      className="bg-premium-bg-main rounded-[5px] overflow-hidden flex items-center justify-center text-premium-text-tertiary font-semibold shadow-sm"
      style={style}
    >
      <AvatarImageOrText
        agentId={agentId}
        agentType={agentType}
        avatar={avatar}
        name={name}
        url={url}
        size={size}
        imageClassName={`w-full h-full ${imageClassName}`}
        textClassName={avatar && avatar.length <= 2 ? "text-sm" : "text-[9px]"}
      />
    </div>
  );
}

export function GroupAvatar({
  session,
  agentsById,
}: {
  session: Session;
  agentsById: Map<string, any>;
}) {
  // 1. 若群聊设置了自定义群头像，优先展示群头像
  const customGroupAvatar = session.avatar;
  if (customGroupAvatar && typeof customGroupAvatar === "string" && customGroupAvatar.trim() !== "") {
    return (
      <div className="size-[38px] rounded-lg overflow-hidden relative bg-muted/25 flex items-center justify-center">
        <AvatarImageOrText
          agentId={session.id}
          agentType="group"
          avatar={customGroupAvatar}
          name={session.name}
          size={38}
          imageClassName="w-full h-full object-cover block"
          textClassName="w-full h-full flex items-center justify-center text-[20px] text-premium-text-tertiary font-medium"
        />
      </div>
    );
  }

  // 2. 收集群内所有成员（包含人类用户与智能体）
  const memberList: GroupMemberInfo[] = [];
  const seenIds = new Set<string>();

  // A. 从 session.metadata.users 提取真人成员（好友、群主等）
  const metaUsers = (session as any).metadata?.users;
  if (Array.isArray(metaUsers)) {
    for (const u of metaUsers) {
      const uid = u?.userId || u?.id;
      if (uid && !seenIds.has(uid)) {
        seenIds.add(uid);
        memberList.push({
          id: uid,
          name: u.displayName || u.name || "群成员",
          avatar: u.avatar || getDefaultUserAvatar(uid),
          type: "user",
        });
      }
    }
  }

  // B. 从 session.metadata.agents 提取智能体成员
  const metaAgents = (session as any).metadata?.agents;
  if (Array.isArray(metaAgents)) {
    for (const a of metaAgents) {
      const aid = a?.agentId || a?.id;
      if (aid && !seenIds.has(aid)) {
        seenIds.add(aid);
        const localAgent = agentsById.get(aid);
        memberList.push({
          id: aid,
          name: a.name || localAgent?.name || aid,
          avatar: a.avatar || localAgent?.avatar || "",
          type: a.type || localAgent?.type || "agent",
        });
      }
    }
  }

  // C. 从 session.memberIds 中补充
  const rawMemberIds = (session as any).memberIds;
  if (Array.isArray(rawMemberIds)) {
    for (const id of rawMemberIds) {
      if (typeof id === "string" && !seenIds.has(id)) {
        seenIds.add(id);
        const localAgent = agentsById.get(id);
        if (localAgent) {
          memberList.push({
            id: localAgent.id,
            name: localAgent.name,
            avatar: localAgent.avatar,
            type: localAgent.type,
          });
        } else if (id.startsWith("u_")) {
          memberList.push({
            id,
            name: "群成员",
            avatar: getDefaultUserAvatar(id),
            type: "user",
          });
        } else {
          memberList.push({
            id,
            name: id,
            avatar: "",
            type: "agent",
          });
        }
      }
    }
  }

  // 3. 针对不同成员数量进行排版
  // 情况 1: 0 个成员 -> 显示高品质的群聊默认图标
  if (memberList.length === 0) {
    return (
      <div className="size-[38px] rounded-lg bg-muted/40 border border-border/20 flex items-center justify-center text-muted-foreground/70">
        <Users size={20} />
      </div>
    );
  }

  // 情况 2: 只有 1 个成员 -> 填满 38x38 单一大头像
  if (memberList.length === 1) {
    const single = memberList[0];
    return (
      <div className="size-[38px] rounded-lg overflow-hidden relative bg-muted/25">
        <AvatarTile
          agentId={single.id}
          agentType={single.type}
          avatar={single.avatar}
          name={single.name}
          style={{ width: 38, height: 38 }}
        />
      </div>
    );
  }

  // 情况 3: 2 ~ 9 个成员 -> 微信标准九宫格经典排版
  const members = memberList.slice(0, 9);
  const count = members.length;
  const isSmallGrid = count > 4; // 5-9 个用 3x3 小网格 (cell=10), 2-4 个用 2x2 网格 (cell=17)
  const cell = isSmallGrid ? 10 : 17;

  // 微信标准坐标映射 (基于 38x38 容器)
  const layout2To9: Record<number, [number, number][]> = {
    2: [
      [1, 10.5],
      [20, 10.5],
    ],
    3: [
      [10.5, 1],
      [1, 20],
      [20, 20],
    ],
    4: [
      [1, 1],
      [20, 1],
      [1, 20],
      [20, 20],
    ],
    5: [
      [8, 8],
      [20, 8],
      [2, 20],
      [14, 20],
      [26, 20],
    ],
    6: [
      [2, 8],
      [14, 8],
      [26, 8],
      [2, 20],
      [14, 20],
      [26, 20],
    ],
    7: [
      [14, 2],
      [2, 14],
      [14, 14],
      [26, 14],
      [2, 26],
      [14, 26],
      [26, 26],
    ],
    8: [
      [8, 2],
      [20, 2],
      [2, 14],
      [14, 14],
      [26, 14],
      [2, 26],
      [14, 26],
      [26, 26],
    ],
    9: [
      [2, 2],
      [14, 2],
      [26, 2],
      [2, 14],
      [14, 14],
      [26, 14],
      [2, 26],
      [14, 26],
      [26, 26],
    ],
  };

  const positions = layout2To9[count] || layout2To9[9];

  return (
    <div className="relative size-[38px] rounded-lg bg-muted/30 border border-border/20 overflow-hidden">
      {members.map((m, idx) => {
        const pos = positions[idx] || [0, 0];
        return (
          <AvatarTile
            key={`${m.id}-${idx}`}
            agentId={m.id}
            agentType={m.type}
            avatar={m.avatar}
            name={m.name}
            style={{
              position: "absolute",
              width: cell,
              height: cell,
              left: pos[0],
              top: pos[1],
            }}
          />
        );
      })}
    </div>
  );
}
