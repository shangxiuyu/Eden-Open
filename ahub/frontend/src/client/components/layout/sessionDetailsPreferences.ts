export interface FileSelectionPayload {
  text: string;
  path: string;
}

export type SessionDetailsDisplayMode = "rightDock" | "leftDock";

const SESSION_DETAILS_DISPLAY_MODE_KEY = "ahub_session_details_display_mode";

export function getPreferredSessionDetailsDisplayMode(): SessionDetailsDisplayMode {
  if (typeof window === "undefined") return "rightDock";
  // 彻底废除 leftDock 别扭模式，统一采用右侧展示
  const saved = localStorage.getItem(SESSION_DETAILS_DISPLAY_MODE_KEY);
  if (saved === "leftDock") {
    localStorage.setItem(SESSION_DETAILS_DISPLAY_MODE_KEY, "rightDock");
  }
  return "rightDock";
}

export function setPreferredSessionDetailsDisplayMode(mode: SessionDetailsDisplayMode) {
  if (typeof window === "undefined") return;
  localStorage.setItem(SESSION_DETAILS_DISPLAY_MODE_KEY, mode);
}
