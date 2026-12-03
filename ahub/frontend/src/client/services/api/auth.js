import { fetchCloud } from "./cloudClient";

const API_BASE = "/api/auth";

async function requestWithFallback(path, options = {}) {
  try {
    const localRes = await fetch(path, options);
    // 只有在本地服务明确告知路由不存在（404）或方法不匹配（405）时，才回退到云端网关
    if (localRes.status === 405 || localRes.status === 404) {
      return fetchCloud(path, options);
    }
    if (localRes.ok) {
      // 仅对注册、登录等需要双向同步的写接口进行静默云端广播，忽略其错误
      if (
        path.includes("/register") ||
        path.includes("/login") ||
        path.includes("/device-onboard")
      ) {
        fetchCloud(path, options).catch(() => {});
      }
      return localRes;
    }
    // 如果本地已经返回了具体的客户端业务错误（例如 400 参数错误、401 凭证失效、403、409 等），
    // 应当直接以本地权威响应为准，严禁无差别向云端网关回退重发（避免无效请求与 405 报错）
    if (localRes.status && localRes.status >= 400 && localRes.status < 500) {
      return localRes;
    }
    // 兼容没有 status 属性但提供响应体的对象（如测试环境 mock）
    if (!localRes.status && localRes.json) {
      return localRes;
    }
    // 仅在本地服务发生 5xx 故障或不可用时，才尝试由云端接管
    return fetchCloud(path, options);
  } catch (err) {
    return fetchCloud(path, options);
  }
}

function errorMessage(detail, fallback) {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (typeof item === "string" ? item : item?.msg))
      .filter(Boolean);
    if (messages.length) return messages.join("；");
  }
  return fallback;
}

async function postJSON(path, body) {
  const res = await requestWithFallback(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const e = await res.json().catch(() => ({}));
    throw new Error(errorMessage(e.detail, "请求失败"));
  }
  return res.json();
}

export const authAPI = {
  /** 探测本机系统名及可用状态 */
  async systemIdentity() {
    const res = await fetch(`${API_BASE}/system-identity`, { method: "GET" });
    if (!res.ok) throw new Error("探测设备失败");
    return res.json();
  },

  /** 实时查重用户名 */
  async checkUsername(username) {
    const res = await fetch(`${API_BASE}/check-username?username=${encodeURIComponent(username || "")}`, { method: "GET" });
    if (!res.ok) throw new Error("校验失败");
    return res.json();
  },

  /** 设备即账号直接入驻 */
  deviceOnboard(username, deviceName) {
    return postJSON("/device-onboard", { username, deviceName });
  },

  /** 注册。返回 { accessToken, refreshToken, expiresIn, user } */
  register(email, password, displayName) {
    return postJSON("/register", { email, password, displayName });
  },

  /** 登录。返回 { accessToken, refreshToken, expiresIn, user } */
  login(email, password) {
    return postJSON("/login", { email, password });
  },

  /** 用 refresh token 换新的 token 对（后端会轮换 refresh）。 */
  refresh(refreshToken) {
    return postJSON("/refresh", { refreshToken });
  },

  /** 登出：吊销 refresh token。 */
  logout(refreshToken) {
    return postJSON("/logout", { refreshToken }).catch(() => ({ success: false }));
  },

  /** 当前用户信息（需带 access token，由全局拦截器注入）。 */
  async me() {
    const res = await requestWithFallback(`${API_BASE}/me`, { method: "GET" });
    if (!res.ok) throw new Error("unauthorized");
    return res.json();
  },

  /** 更新当前用户资料（昵称/头像），返回最新 user。 */
  async updateProfile(displayName, avatar) {
    const body = { displayName, display_name: displayName, avatar };
    const res = await requestWithFallback(`${API_BASE}/me`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const e = await res.json().catch(() => ({}));
      throw new Error(e.detail || "保存个人资料失败");
    }
    return res.json();
  },

  /** 上传当前用户头像。优先上传至云网关，确保好友和跨端设备能够正常访问头像。 */
  async uploadAvatar(payload) {
    try {
      const cloudRes = await fetchCloud(`${API_BASE}/avatar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (cloudRes.ok) {
        const cloudData = await cloudRes.json();
        if (cloudData && cloudData.success !== false && cloudData.avatar) {
          // 异步同步到本地存储，备离线使用
          fetch(`${API_BASE}/avatar`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          }).catch(() => {});
          return cloudData;
        }
      }
    } catch (_) {}

    const res = await requestWithFallback(`${API_BASE}/avatar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const e = await res.json().catch(() => ({}));
      throw new Error(e.detail || e.error || "上传头像失败");
    }
    const data = await res.json();
    if (data && data.success === false) {
      throw new Error(data.error || "上传头像失败");
    }
    return data;
  },

  /** 若当前用户的头像是本地私有路径（如 /avatars/{uuid}），尝试静默同步至云端公网存储 */
  async syncLocalAvatarToCloud(user) {
    if (!user || user.id === "guest") return null;
    const avatar = (user.avatar || "").trim();
    if (
      !avatar ||
      avatar.startsWith("oba://") ||
      avatar.startsWith("/uploads/avatars/") ||
      avatar.startsWith("/avatars/avatar_") ||
      /^https?:\/\//i.test(avatar) ||
      avatar.startsWith("/icons/")
    ) {
      return null;
    }
    try {
      const res = await fetch(avatar);
      if (!res.ok) return null;
      const blob = await res.blob();
      return new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = async () => {
          const dataUrl = reader.result;
          if (typeof dataUrl === "string" && dataUrl.startsWith("data:")) {
            try {
              const uploaded = await this.uploadAvatar({
                content: dataUrl,
                mime: blob.type || "image/png",
                filename: "avatar.png",
              });
              if (
                uploaded?.avatar &&
                (uploaded.avatar.startsWith("/uploads/avatars/") ||
                  uploaded.avatar.startsWith("/avatars/avatar_"))
              ) {
                await this.updateProfile(user.displayName || user.nickname || "", uploaded.avatar);
                resolve(uploaded.avatar);
                return;
              }
            } catch (_) {}
          }
          resolve(null);
        };
        reader.onerror = () => resolve(null);
        reader.readAsDataURL(blob);
      });
    } catch (_) {
      return null;
    }
  },
};
