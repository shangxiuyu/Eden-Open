import type { AgentDefinition } from "@shared/types";
import { isFavoritesContactAgent } from "~/constants/favoritesContact";

export function isVisibleAgent(agent: AgentDefinition): boolean {
  return (agent as any)?.installed !== false && !isFavoritesContactAgent(agent);
}

export function visibleAgentRoster(agents: AgentDefinition[]): AgentDefinition[] {
  return agents.filter(isVisibleAgent);
}
