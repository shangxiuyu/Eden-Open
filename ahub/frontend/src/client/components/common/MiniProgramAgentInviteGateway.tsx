import { useCallback, useEffect, useMemo, useState } from "react";
import type { RefObject } from "react";
import { UserPlus } from "lucide-react";
import type { AgentDefinition, ShareRef, Session, WSMessage } from "@shared/types";
import { useEdenStore } from "~/store/useEdenStore";
import { wsClient } from "~/utils/WebSocketClient";
import { isFavoritesContactAgent } from "~/constants/favoritesContact";
import AgentPickerDialog from "@/components/common/AgentPickerDialog";

type MiniProgramInviteRequest = {
  requestId?: string;
  title?: string;
  subtitle?: string;
  mode?: "single" | "multi";
  context?: Record<string, any>;
};

type MiniProgramAgentInviteGatewayOptions = {
  iframeRef: RefObject<HTMLIFrameElement | null>;
  sessionId: string;
  appId: string;
  appName?: string;
  appDescription?: string;
  appAvatar?: string;
  appVersion?: string;
};

type InviteResultAgent = {
  id: string;
  name: string;
  avatar?: string;
  description?: string;
  displayId?: string;
  targetSessionId?: string;
};

function toResultAgent(agent: AgentDefinition, targetSessionId?: string): InviteResultAgent {
  return {
    id: agent.id,
    name: agent.name,
    avatar: agent.avatar,
    description: agent.description,
    displayId: (agent as any).displayId || (agent.metadata as any)?.address || agent.id,
    targetSessionId,
  };
}

function findDirectSessionForAgent(agentId: string, sessionList: Session[]): Session | undefined {
  return sessionList.find((session: any) => {
    if (session.type === "direct" && session.agentId === agentId) return true;
    const memberIds = Array.isArray(session.memberIds) ? session.memberIds : [];
    return memberIds.length === 1 && memberIds[0] === agentId;
  });
}

function makeMiniProgramShare(options: MiniProgramAgentInviteGatewayOptions): ShareRef {
  return {
    type: "miniProgram",
    id: options.appId,
    title: options.appName || options.appId || "未命名小程序",
    description: options.appDescription || "Eden 小程序",
    sourceName: "小程序",
    avatar: options.appAvatar,
    url: `/mp-runner/${encodeURIComponent(options.sessionId)}/${encodeURIComponent(options.appId)}`,
    metadata: {
      version: options.appVersion,
    },
  };
}

export function useMiniProgramAgentInviteGateway(options: MiniProgramAgentInviteGatewayOptions) {
  const { iframeRef, appId, appName } = options;
  const agents = useEdenStore((state) => state.agents);
  const sessions = useEdenStore((state) => state.sessions);
  const [pendingRequest, setPendingRequest] = useState<MiniProgramInviteRequest | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!agents.length) wsClient.send({ type: "get_agents", data: {} });
    if (!sessions.length) wsClient.getSessionList();
  }, [agents.length, sessions.length]);

  const inviteableAgents = useMemo(
    () => agents.filter((agent) => !agent.isOrchestrator && agent.type !== "web" && !isFavoritesContactAgent(agent)),
    [agents]
  );

  const pickerItems = useMemo(
    () =>
      inviteableAgents.map((agent) => ({
        key: agent.id,
        label: agent.name,
        avatar: agent.avatar,
        hint: (agent as any).displayId || (agent.metadata as any)?.address || agent.description,
      })),
    [inviteableAgents]
  );

  const postInviteResult = useCallback(
    (params: Record<string, any>) => {
      iframeRef.current?.contentWindow?.postMessage(
        {
          jsonrpc: "2.0",
          method: "agent_invite_result",
          params,
        },
        "*"
      );
    },
    [iframeRef]
  );

  const handleMiniProgramMessage = useCallback((data: any) => {
    if (!data || typeof data !== "object") return false;
    if (data.method !== "openAgentInvite") return false;
    setPendingRequest({
      requestId: data.params?.requestId || `${Date.now()}`,
      title: data.params?.title,
      subtitle: data.params?.subtitle,
      mode: data.params?.mode === "multi" ? "multi" : "single",
      context: data.params?.context || {},
    });
    return true;
  }, []);

  const findOrCreateDirectSession = useCallback(async (agent: AgentDefinition): Promise<Session> => {
    const existing = findDirectSessionForAgent(agent.id, useEdenStore.getState().sessions);
    if (existing) return existing;

    return new Promise<Session>((resolve, reject) => {
      let unsubscribe: (() => void) | null = null;
      const timer = window.setTimeout(() => {
        unsubscribe?.();
        const lateSession = findDirectSessionForAgent(agent.id, useEdenStore.getState().sessions);
        if (lateSession) resolve(lateSession);
        else reject(new Error(`创建 ${agent.name} 单聊超时`));
      }, 6000);

      unsubscribe = wsClient.subscribe((message: WSMessage) => {
        if (message.type !== "session_created") return;
        const session = message.data as Session;
        if (!findDirectSessionForAgent(agent.id, [session])) return;
        window.clearTimeout(timer);
        unsubscribe?.();
        resolve(session);
      });

      wsClient.createSession({
        type: "direct",
        agentIds: [agent.id],
        metadata: {
          silent: true,
          activate: false,
          source: "mini_program_invite",
        },
      });
    });
  }, []);

  const closeInvite = useCallback(() => {
    if (pendingRequest) {
      postInviteResult({
        requestId: pendingRequest.requestId,
        cancelled: true,
        agents: [],
        addedAgentIds: [],
      });
    }
    setPendingRequest(null);
    setBusy(false);
  }, [pendingRequest, postInviteResult]);

  const confirmInvite = useCallback(
    async (_actionId: string, selectedKeys: string[]) => {
      if (!pendingRequest || selectedKeys.length === 0) return;
      setBusy(true);

      try {
        const selectedIds =
          pendingRequest.mode === "multi" ? selectedKeys : selectedKeys.slice(0, 1);
        const selectedAgents = selectedIds
          .map((id) => agents.find((agent) => agent.id === id))
          .filter(Boolean) as AgentDefinition[];
        if (!selectedAgents.length) {
          setBusy(false);
          return;
        }

        const invitedAgents: InviteResultAgent[] = [];
        for (const agent of selectedAgents) {
          const targetSession = await findOrCreateDirectSession(agent);
          invitedAgents.push(toResultAgent(agent, targetSession.id));

          wsClient.sendMessage({
            sessionId: targetSession.id,
            content: `${agent.name}，邀请你一起参与「${appName || appId}」。请查看这张小程序卡片，并按小程序里的当前局面和动作提示参与。`,
            share: makeMiniProgramShare(options),
          });
        }

        postInviteResult({
          requestId: pendingRequest.requestId,
          cancelled: false,
          agents: invitedAgents,
          addedAgentIds: selectedIds,
          targetSessionIds: invitedAgents.map((agent) => agent.targetSessionId).filter(Boolean),
          delivery: "direct_chat",
        });
        setPendingRequest(null);
      } catch (error) {
        postInviteResult({
          requestId: pendingRequest.requestId,
          cancelled: true,
          error: error instanceof Error ? error.message : "邀请失败",
          agents: [],
          addedAgentIds: [],
        });
      } finally {
        setBusy(false);
      }
    },
    [agents, appId, appName, findOrCreateDirectSession, options, pendingRequest, postInviteResult]
  );

  const inviteGateway = pendingRequest ? (
    <AgentPickerDialog
      title={pendingRequest.title || "邀请 AI 搭子"}
      subtitle={pendingRequest.subtitle || `选择 Eden Agent 加入「${appName || appId}」`}
      items={pickerItems}
      emptyText="当前没有可调用小程序工具的 Agent"
      busy={busy}
      actions={[
        {
          id: "invite",
          label: busy ? "邀请中…" : "邀请",
          icon: <UserPlus size={14} />,
          requireSelection: true,
        },
      ]}
      onConfirm={confirmInvite}
      onClose={closeInvite}
    />
  ) : null;

  return { handleMiniProgramMessage, inviteGateway };
}
