/**
 * [INPUT]: 读 useSeedStore / useEdenStore / window.ahubCapture
 * [OUTPUT]: 对外提供 useSeedSync，把主进程采集到的对话推给后端 Seed 存储
 * [POS]: hooks/ 的采集同步模块，挂在应用根上——采集发生在网页 agent 页，不在 Seed 页
 * [PROTOCOL]: 变更时更新头部并检查 hooks/ 的 CLAUDE.md
 *
 * 采集本身仍由主进程写本地 JSONL（那是主存储）；这里只是把变化的那一场增量推给后端，
 * 好让蒸馏不必再依赖易失的内存房间态。推送失败不影响采集——本地那份永远在。
 */
import React from "react";
import { useEdenStore } from "@/store/useEdenStore";
import { useSeedStore, captureKeyForAgent } from "@/store/useSeedStore";

function capApi() {
  return typeof window !== "undefined" ? window.ahubCapture : undefined;
}

function hostFromUrl(url) {
  try {
    return new URL(url, "https://_local_").hostname || "";
  } catch {
    return "";
  }
}

function isWebAgent(agent) {
  return agent?.type === "web" || agent?.category === "web";
}

async function pushConversation(key, conversation) {
  const host = hostFromUrl(conversation?.url);
  if (!key || !conversation?.convId || !host) return;
  const messages = (conversation.messages || [])
    .filter((message) => message && typeof message.content === "string" && message.content.length)
    .map((message) => ({ role: message.role, content: message.content }));
  if (!messages.length) return;

  await fetch("/api/seed/ingest", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      captureKey: key,
      sourceHost: host,
      conversationId: conversation.convId,
      sourceKind: conversation.source || "unknown",
      url: conversation.url || "",
      title: conversation.title || "",
      sourceUpdatedAt: conversation.updatedAt || Date.now(),
      aliases: Array.isArray(conversation.aliases) ? conversation.aliases : [],
      messages,
    }),
  });
}

export function useSeedSync() {
  const enabled = useSeedStore((s) => s.enabled);
  const disabledIds = useSeedStore((s) => s.disabledIds);
  const agents = useEdenStore((s) => s.agents);

  React.useEffect(() => {
    const api = capApi();
    if (!api || !enabled || !api.onUpdate) return;
    let cancelled = false;

    const webAgentIds = (agents || []).filter(isWebAgent).map((agent) => agent.id);
    const authorized = webAgentIds.filter((id) => !disabledIds.includes(id));

    const pushOne = async (key, convId) => {
      try {
        const res = await api.getConversation(key, convId);
        if (cancelled || !res?.conversation) return;
        await pushConversation(key, res.conversation);
      } catch {
        /* 本地采集不受影响 */
      }
    };

    // 打开开关时先补一次全量：只在变化时推送的话，开关打开之前采集到的对话
    // 永远不会进后端，Seed 页面看起来就是空的。
    const backfill = async () => {
      for (const agentId of authorized) {
        if (cancelled) return;
        const key = captureKeyForAgent(agentId);
        try {
          const res = await api.get(key);
          for (const conversation of res?.conversations || []) {
            if (cancelled) return;
            await pushConversation(key, conversation).catch(() => {});
          }
        } catch {
          /* 单个来源失败不拖累其它来源 */
        }
      }
    };
    backfill();

    const off = api.onUpdate((payload) => {
      const key = payload?.key;
      const convId = payload?.convId;
      if (key && convId) pushOne(key, convId);
    });

    return () => {
      cancelled = true;
      try {
        off && off();
      } catch {}
    };
  }, [enabled, disabledIds, agents]);
}
