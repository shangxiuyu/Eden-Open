import { fetchCloud, handleCloudResponse as handleResponse } from "./cloudClient";

let _localBackendMissingFriendsRoute = false;

async function isMissingLocalRoute404(res) {
  if (res.status !== 404) return false;
  try {
    const json = await res.clone().json();
    // 只有 FastAPI 默认路由缺失会返回精确的 "Not Found"；业务 404（如"目标用户不存在"）不得触发降级
    return json && (json.detail === "Not Found" || json.error === "Not Found");
  } catch (_) {
    return false;
  }
}

async function requestWithFallback(path, options = {}) {
  // 如果已确定本地旧版安装包缺少好友路由，直接走云端，避免 405/404 错误
  if (_localBackendMissingFriendsRoute) {
    return fetchCloud(path, options);
  }

  try {
    const localRes = await fetch(path, options);

    // 1. 本地旧后端对不存在的 POST 路由返回 405 (Method Not Allowed)
    // 2. 本地旧后端路由缺失返回标准 {"detail":"Not Found"} 404（业务 404 直接透传）
    if (localRes.status === 405 || (await isMissingLocalRoute404(localRes))) {
      _localBackendMissingFriendsRoute = true;
      return fetchCloud(path, options);
    }

    // 3. 本地旧后端 catch-all 返回 200 {"error":"Not Found"}
    if (localRes.ok) {
      const cloned = localRes.clone();
      try {
        const json = await cloned.json();
        if (
          json &&
          json.error === "Not Found" &&
          typeof json.path === "string" &&
          json.path.startsWith("api/friends")
        ) {
          _localBackendMissingFriendsRoute = true;
          return fetchCloud(path, options);
        }
      } catch (_) {}
      return localRes;
    }

    return localRes;
  } catch (err) {
    // 偶发网络抖动仅本次回退云端，不永久锁死本地代理
    return fetchCloud(path, options);
  }
}

export const friendsAPI = {
  /**
   * 搜索用户（支持邮箱、昵称、ID）
   */
  async searchUsers(query) {
    const res = await requestWithFallback(`/api/friends/search?q=${encodeURIComponent(query || "")}`);
    const data = await handleResponse(res);
    return data.users || [];
  },

  /**
   * 获取好友列表
   */
  async fetchFriends() {
    const res = await requestWithFallback("/api/friends/list");
    const data = await handleResponse(res);
    return data.friends || [];
  },

  /**
   * 发送好友申请
   */
  async sendRequest(targetUserId, message = "") {
    const res = await requestWithFallback("/api/friends/request", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ targetUserId, message }),
    });
    return handleResponse(res);
  },

  /**
   * 获取收发的好友申请记录
   */
  async fetchRequests() {
    const res = await requestWithFallback("/api/friends/requests");
    const data = await handleResponse(res);
    return {
      requests: data.requests || [],
      pendingCount: data.pendingCount || 0,
    };
  },

  /**
   * 获取待处理申请计数
   */
  async fetchPendingCount() {
    const res = await requestWithFallback("/api/friends/pending-count");
    const data = await handleResponse(res);
    return data.count || 0;
  },

  /**
   * 接受好友申请
   */
  async acceptRequest(requestId) {
    const res = await requestWithFallback(`/api/friends/requests/${encodeURIComponent(requestId)}/accept`, {
      method: "POST",
    });
    return handleResponse(res);
  },

  /**
   * 拒绝好友申请
   */
  async rejectRequest(requestId) {
    const res = await requestWithFallback(`/api/friends/requests/${encodeURIComponent(requestId)}/reject`, {
      method: "POST",
    });
    return handleResponse(res);
  },

  /**
   * 设置好友备注名
   */
  async setAlias(friendId, alias) {
    const res = await requestWithFallback(`/api/friends/${encodeURIComponent(friendId)}/alias`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ alias }),
    });
    return handleResponse(res);
  },

  /**
   * 删除好友
   */
  async deleteFriend(friendId) {
    const res = await requestWithFallback(`/api/friends/${encodeURIComponent(friendId)}`, {
      method: "DELETE",
    });
    return handleResponse(res);
  },

  /**
   * 获取或开启与好友的单聊会话
   */
  async startChat(friendId) {
    const res = await requestWithFallback(`/api/friends/${encodeURIComponent(friendId)}/chat`, {
      method: "POST",
    });
    return handleResponse(res);
  },
};
