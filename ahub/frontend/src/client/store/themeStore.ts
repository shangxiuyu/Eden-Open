import { create } from "zustand";
import { persist } from "zustand/middleware";

export type ThemeMode = "system" | "light" | "dark";
export type ThemeAccent =
  | "classic"
  | "burgundy"
  | "sage"
  | "indigo"
  | "caramel"
  | "lavender"
  | "rose"
  | "teal";

export type ThemeId =
  | "light"
  | "dark"
  | "burgundy"
  | "sage"
  | "indigo"
  | "caramel"
  | "lavender"
  | "rose"
  | "teal"
  | "dark-burgundy"
  | "dark-sage"
  | "dark-indigo"
  | "dark-caramel"
  | "dark-lavender"
  | "dark-rose"
  | "dark-teal";

export type ThemePreference = ThemeMode | ThemeAccent | ThemeId;

export function isDarkMode(mode: ThemeMode, isSystemDark: boolean): boolean {
  return mode === "system" ? isSystemDark : mode === "dark";
}

export function isDarkTheme(theme: string): boolean {
  return theme === "dark" || theme.startsWith("dark-");
}

export function computeActiveTheme(
  mode: ThemeMode,
  accent: ThemeAccent,
  isSystemDark: boolean
): ThemeId {
  const dark = isDarkMode(mode, isSystemDark);
  if (dark) {
    return accent === "classic" ? "dark" : (`dark-${accent}` as ThemeId);
  }
  return accent === "classic" ? "light" : (accent as ThemeId);
}

function getSystemPrefersDark(): boolean {
  return (
    typeof window !== "undefined" &&
    !!window.matchMedia?.("(prefers-color-scheme: dark)")?.matches
  );
}

interface ThemeState {
  mode: ThemeMode;
  accent: ThemeAccent;
  theme: ThemeId;
  /** 兼容旧版 themePreference */
  themePreference: ThemePreference;
  setMode: (mode: ThemeMode) => void;
  setAccent: (accent: ThemeAccent) => void;
  /** 兼容旧版调用 */
  setTheme: (pref: ThemePreference) => void;
  applySystemTheme: (isDark: boolean) => void;
}

export const useThemeStore = create<ThemeState>()(
  persist(
    (set, get) => ({
      mode: "system",
      accent: "classic",
      theme: computeActiveTheme("system", "classic", getSystemPrefersDark()),
      themePreference: "system",

      setMode: (mode) =>
        set((state) => {
          const sysDark = getSystemPrefersDark();
          const theme = computeActiveTheme(mode, state.accent, sysDark);
          return {
            mode,
            theme,
            themePreference: mode,
          };
        }),

      setAccent: (accent) =>
        set((state) => {
          const sysDark = getSystemPrefersDark();
          const theme = computeActiveTheme(state.mode, accent, sysDark);
          return {
            accent,
            theme,
          };
        }),

      setTheme: (pref) => {
        // 兼容旧版直接传入 theme id 或 mode
        if (pref === "system" || pref === "light" || pref === "dark") {
          get().setMode(pref);
        } else if ((pref as any) === "desert") {
          // 移除沙漠经典，迁移到暗黑
          get().setMode("dark");
          get().setAccent("classic");
        } else {
          // 认为是设置强调色
          const accentMap: Record<string, ThemeAccent> = {
            burgundy: "burgundy",
            sage: "sage",
            indigo: "indigo",
            caramel: "caramel",
            lavender: "lavender",
            rose: "rose",
            azure: "rose",
            terracotta: "rose",
            teal: "teal",
            classic: "classic",
          };
          const resolvedAccent = accentMap[pref] || "classic";
          get().setAccent(resolvedAccent);
        }
      },

      applySystemTheme: (isDark) =>
        set((state) => {
          if (state.mode === "system") {
            return {
              theme: computeActiveTheme("system", state.accent, isDark),
            };
          }
          return {};
        }),
    }),
    {
      name: "eden-theme-storage",
      partialize: (state) => ({
        mode: state.mode,
        accent: state.accent,
        theme: state.theme,
        themePreference: state.themePreference,
      }),
      onRehydrateStorage: () => (state) => {
        if (!state) return;
        const rawAny = state as any;
        // 迁移历史旧字段
        if (!state.mode) {
          if (rawAny.themePreference === "light" || rawAny.themePreference === "dark" || rawAny.themePreference === "system") {
            state.mode = rawAny.themePreference;
          } else {
            state.mode = "system";
          }
        }
        if (!state.accent) {
          const validAccents: ThemeAccent[] = [
            "burgundy",
            "sage",
            "indigo",
            "caramel",
            "lavender",
            "rose",
            "teal",
          ];
          if (rawAny.themePreference === "terracotta" || rawAny.themePreference === "azure" || rawAny.theme === "terracotta" || rawAny.theme === "azure") {
            state.accent = "rose";
          } else if (validAccents.includes(rawAny.themePreference as any)) {
            state.accent = rawAny.themePreference as ThemeAccent;
          } else if (validAccents.includes(rawAny.theme as any)) {
            state.accent = rawAny.theme as ThemeAccent;
          } else {
            state.accent = "classic";
          }
        }
        if ((state.accent as any) === "terracotta" || (state.accent as any) === "azure") {
          state.accent = "rose";
        }
        // 如果旧数据遗留了 desert，清理为 classic
        if ((state.accent as any) === "desert" || (state.theme as any) === "desert") {
          state.accent = "classic";
        }
        state.theme = computeActiveTheme(
          state.mode,
          state.accent,
          getSystemPrefersDark()
        );
      },
    }
  )
);
