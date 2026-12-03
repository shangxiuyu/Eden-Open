export interface PinnedMiniProgram {
  id: string;
  name: string;
  icon?: string;
}

export const PINNED_MINI_PROGRAMS_EVENT = "ahub:pinned-mini-programs-changed";
export const MAX_PINNED_MINI_PROGRAMS = 5;

const STORAGE_KEY = "ahub:pinned-mini-programs";

const safeParse = (raw: string | null): PinnedMiniProgram[] => {
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed)
      ? parsed.filter((item) => item && typeof item.id === "string")
      : [];
  } catch {
    return [];
  }
};

export const getPinnedMiniPrograms = (): PinnedMiniProgram[] => {
  if (typeof window === "undefined") return [];
  return safeParse(window.localStorage.getItem(STORAGE_KEY)).slice(0, MAX_PINNED_MINI_PROGRAMS);
};

export const setPinnedMiniPrograms = (apps: PinnedMiniProgram[]) => {
  if (typeof window === "undefined") return;
  const limitedApps = apps.slice(0, MAX_PINNED_MINI_PROGRAMS);
  window.localStorage.setItem(STORAGE_KEY, JSON.stringify(limitedApps));
  window.dispatchEvent(new CustomEvent(PINNED_MINI_PROGRAMS_EVENT, { detail: limitedApps }));
};

export const isMiniProgramPinned = (appId: string) =>
  getPinnedMiniPrograms().some((app) => app.id === appId);

export const pinMiniProgram = (app: PinnedMiniProgram) => {
  const current = getPinnedMiniPrograms();
  const next = [
    { id: app.id, name: app.name || app.id, icon: app.icon },
    ...current.filter((item) => item.id !== app.id)
  ].slice(0, MAX_PINNED_MINI_PROGRAMS);
  setPinnedMiniPrograms(next);
  return next;
};

export const unpinMiniProgram = (appId: string) => {
  const next = getPinnedMiniPrograms().filter((app) => app.id !== appId);
  setPinnedMiniPrograms(next);
  return next;
};
