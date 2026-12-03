/**
 * [INPUT]: 依赖 zustand, @/services/api (authAPI)
 * [OUTPUT]: useAuthStore hook + getAccessToken() + installAuthFetch()
 * [POS]: store/ 的认证状态（SaaS 阶段 1 · M5）。邮箱 + 密码 + JWT。
 *
 * 体验目标：第一次注册/登录后，以后打开 App 用持久化的 refresh token 静默换
 * access token，不再让用户输密码（只有 refresh 过期/登出才需重新登录）。
 * - access token 只放内存（不落盘，降低泄露面），并镜像到 state.token 兼容旧消费方。
 * - refresh token + user 持久化到 localStorage（Electron 跨重启 → 免密登录）。
 * - installAuthFetch() 给所有 /api/* 调用注入 Authorization 并在 401 时自动刷新重试。
 */

import { create } from "zustand";
import { persist } from "zustand/middleware";
import { authAPI } from "@/services/api";
import { clearCloudTokenCache, registerCloudAuthProvider } from "@/services/api/cloudClient";
import { runAuthSessionCleanup } from "@/services/authSessionLifecycle";

// access token lives in module memory only (never persisted to disk).
let accessToken = null;
export const getAccessToken = () => accessToken;

let _bootstrappingPromise = null;

export const useAuthStore = create(
  persist(
    (set, get) => {
      // Apply a fresh { accessToken, refreshToken, user } token pair.
      const applyPair = (pair) => {
        accessToken = pair.accessToken;
        set({
          user: pair.user,
          token: pair.accessToken, // legacy mirror (e.g. agentx ws)
          refreshToken: pair.refreshToken,
          isAuthenticated: true,
        });
      };
      const clearSession = async () => {
        accessToken = null;
        clearCloudTokenCache();
        set({ user: null, token: null, refreshToken: null, isAuthenticated: false });
        await runAuthSessionCleanup();
      };

      return {
        user: null,
        token: null,
        refreshToken: null,
        isAuthenticated: false,
        // false until bootstrap() resolves, so the app can show a splash instead
        // of flashing the login page before a silent refresh completes.
        ready: false,

        // 注册（邮箱 + 密码）。第一个注册者成为 owner 并继承历史数据。
        register: async (email, password, displayName) => {
          try {
            applyPair(await authAPI.register(email, password, displayName));
            return { success: true, user: get().user };
          } catch (error) {
            return { success: false, error: error.message };
          }
        },

        // 设备免密入驻。
        deviceOnboard: async (username, deviceName) => {
          try {
            applyPair(await authAPI.deviceOnboard(username, deviceName));
            return { success: true, user: get().user };
          } catch (error) {
            return { success: false, error: error.message };
          }
        },

        // 登录（邮箱 + 密码）。
        login: async (email, password) => {
          try {
            applyPair(await authAPI.login(email, password));
            return { success: true, user: get().user };
          } catch (error) {
            return { success: false, error: error.message };
          }
        },

        // 游客登录（仅本地态，不取真实 token；用于后端未开启鉴权的开发场景）。
        guestLogin: async () => {
          accessToken = "guest-token";
          set({
            user: { id: "guest", username: "Guest", email: "guest@example.com", role: "guest", avatar: "" },
            token: "guest-token",
            refreshToken: "guest-refresh",
            isAuthenticated: true,
          });
          return { success: true };
        },

        // 用持久化的 refresh token 静默换 access token（后端会轮换 refresh）。
        refresh: async () => {
          const user = get().user;
          const rt = get().refreshToken;
          if (rt === "guest-refresh" || (user && (user.id === "guest" || user.role === "guest"))) {
            accessToken = "guest-token";
            set({ token: "guest-token", isAuthenticated: true });
            return true;
          }
          if (!rt) {
            await clearSession();
            return false;
          }
          try {
            applyPair(await authAPI.refresh(rt));
            return true;
          } catch (error) {
            // refresh 失效 → 会话结束，回到登录。
            await clearSession();
            return false;
          }
        },

        // 应用启动时调用一次：有持久化凭证就恢复/静默登录。
        bootstrap: async () => {
          if (_bootstrappingPromise) return _bootstrappingPromise;

          const run = async () => {
            let user = get().user;
            let token = get().token;
            let rt = get().refreshToken;

            // 若 Zustand 尚未从 localStorage 完成水合，尝试从 storage 兜底读取
            if ((!rt && !token && !user) && typeof window !== "undefined" && window.localStorage) {
              try {
                const stored = JSON.parse(localStorage.getItem("eden-auth-storage") || "{}");
                if (stored?.state) {
                  user = stored.state.user || user;
                  token = stored.state.token || token;
                  rt = stored.state.refreshToken || rt;
                }
              } catch {
                // ignore JSON parse error
              }
            }

            if (rt === "guest-refresh" || (user && (user.id === "guest" || user.role === "guest"))) {
              accessToken = "guest-token";
              set({
                user: user || { id: "guest", username: "Guest", email: "guest@example.com", role: "guest", avatar: "" },
                token: "guest-token",
                refreshToken: "guest-refresh",
                isAuthenticated: true,
                ready: true,
              });
              return;
            }

            // 若已有有效 token 与 user（例如从已登录的主窗口/同一客户端新开独立窗口），直接恢复已认证态
            if (token && user) {
              accessToken = token;
              set({
                token,
                user,
                refreshToken: rt,
                isAuthenticated: true,
                ready: true,
              });
              return;
            }

            if (!rt) {
              set({ ready: true });
              return;
            }

            await get().refresh();
            set({ ready: true });
          };

          _bootstrappingPromise = run().finally(() => {
            _bootstrappingPromise = null;
          });

          return _bootstrappingPromise;
        },

        // 登出：吊销 refresh token 并清空会话。
        logout: async () => {
          const rt = get().refreshToken;
          if (rt) {
            try { await authAPI.logout(rt); } catch (e) { /* ignore */ }
          }
          await clearSession();
        },

        // 更新个人资料。真实账号写后端，游客模式只保留本地态。
        updateProfile: async (displayName, avatar) => {
          const cleanDisplayName = (displayName || "").trim();
          const cleanAvatar = (avatar || "").trim();
          const current = get().user;
          if (!current) return { success: false, error: "未登录" };

          if (current.id === "guest" || (!get().refreshToken && !get().token)) {
            set({
              user: {
                ...current,
                displayName: cleanDisplayName || current.displayName,
                nickname: cleanDisplayName || current.nickname,
                avatar: cleanAvatar,
              },
            });
            return { success: true, user: get().user };
          }

          try {
            const updated = await authAPI.updateProfile(cleanDisplayName, cleanAvatar);
            set({
              user: {
                ...current,
                ...updated,
                nickname: updated.displayName || current.nickname,
              },
            });
            return { success: true, user: get().user };
          } catch (error) {
            return { success: false, error: error.message || "保存个人资料失败" };
          }
        },
      };
    },
    {
      name: "eden-auth-storage",
      partialize: (state) => ({
        token: state.token,
        refreshToken: state.refreshToken,
        user: state.user,
        isAuthenticated: Boolean(state.isAuthenticated && (state.token || state.refreshToken)),
      }),
      onRehydrateStorage: () => (state) => {
        if (state?.token) {
          accessToken = state.token;
          useAuthStore.setState({ isAuthenticated: true });
          if (state.user) {
            setTimeout(() => {
              authAPI.syncLocalAvatarToCloud(state.user).catch(() => { });
            }, 1000);
          }
        } else if (state?.refreshToken === "guest-refresh" || state?.user?.id === "guest") {
          accessToken = "guest-token";
          useAuthStore.setState({ token: "guest-token", isAuthenticated: true });
        }
      },
    }
  )
);

registerCloudAuthProvider(() => {
  const state = useAuthStore?.getState?.() || {};
  return {
    user: state.user,
    token: getAccessToken() || state.token,
  };
});

// --- Global fetch interceptor ------------------------------------------------
// Injects the bearer token into same-origin /api/* calls (except /api/auth/*)
// and transparently refreshes + retries once on a 401. Installed once so the
// dozens of existing fetch("/api/...") call sites need no changes.
const _origFetch = window.fetch.bind(window);
let _installed = false;
let _refreshing = null;

function urlOf(input) {
  if (typeof input === "string") return input;
  if (input instanceof URL) return input.pathname;
  return input && input.url ? input.url : "";
}
function isProtectedResource(url) {
  let path = url;
  if (url.startsWith("http://") || url.startsWith("https://")) {
    try {
      const parsed = new URL(url);
      if (typeof window !== "undefined" && window.location && parsed.origin !== window.location.origin) {
        return false;
      }
      path = parsed.pathname;
    } catch (_) {
      return false;
    }
  }
  if (path.startsWith("/uploads/")) return true;
  return path.startsWith("/api/") && ![
    "/api/auth/register",
    "/api/auth/login",
    "/api/auth/refresh",
    "/api/auth/logout",
    "/api/auth/forgot-password",
    "/api/auth/reset-password",
    "/api/auth/verify-email/confirm",
    "/api/auth/system-identity",
    "/api/auth/check-username",
    "/api/auth/device-onboard",
    "/api/auth/cloud-session",
  ].some((publicPath) => path.startsWith(publicPath));
}
function withAuth(init, token) {
  const headers = new Headers((init && init.headers) || {});
  headers.set("Authorization", `Bearer ${token}`);
  return { ...(init || {}), headers };
}

export function installAuthFetch() {
  if (_installed) return;
  _installed = true;
  window.fetch = async (input, init) => {
    const url = urlOf(input);
    if (!isProtectedResource(url)) return _origFetch(input, init);

    const token = getAccessToken();
    let res = await _origFetch(input, token ? withAuth(init, token) : init);
    if (res.status !== 401) return res;

    // 401 → refresh once (dedup concurrent refreshes) → retry.
    if (!_refreshing) {
      _refreshing = useAuthStore.getState().refresh().finally(() => { _refreshing = null; });
    }
    const ok = await _refreshing;
    const fresh = getAccessToken();
    if (ok && fresh) {
      res = await _origFetch(input, withAuth(init, fresh));
    }
    return res;
  };
}
