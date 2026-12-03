import type { AgentDefinition, Session } from "@shared/types";

export const FAVORITES_CONTACT_ID = "eden-favorites@system";
export const FAVORITES_CONTACT_KIND = "favorite_sink";
export const FAVORITES_CONTACT_NAME = "收藏";

export function isFavoritesContactAgent(agent?: Pick<AgentDefinition, "id" | "metadata"> | null): boolean {
  return agent?.id === FAVORITES_CONTACT_ID || agent?.metadata?.kind === FAVORITES_CONTACT_KIND;
}

export function isFavoritesContactSession(session?: Session | null): boolean {
  const metadata = (session as any)?.metadata || {};
  return metadata.kind === FAVORITES_CONTACT_KIND || (session?.type === "direct" && (session as any).agentId === FAVORITES_CONTACT_ID);
}
