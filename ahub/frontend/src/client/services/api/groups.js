import { fetchCloud, handleCloudResponse as handleResponse } from "./cloudClient";

let _localBackendMissingGroupsRoute = false;

async function isMissingLocalRoute404(res) {
  if (res.status !== 404) return false;
  try {
    const json = await res.clone().json();
    // 仅识别路由缺失的 "Not Found"，业务 404（如"群聊或会话不存在"）直接返回给调用方
    return json && (json.detail === "Not Found" || json.error === "Not Found");
  } catch (_) {
    return false;
  }
}

async function requestWithFallback(path, options = {}) {
  // 优先走本地后端代理（复用服务端云端凭证），若本地为旧版缺少 /api/groups 路由再自动回退直连云端
  if (_localBackendMissingGroupsRoute) {
    return fetchCloud(path, options);
  }

  try {
    const localRes = await fetch(path, options);
    if (localRes.status === 405 || (await isMissingLocalRoute404(localRes))) {
      _localBackendMissingGroupsRoute = true;
      return fetchCloud(path, options);
    }
    if (localRes.ok) {
      const cloned = localRes.clone();
      try {
        const json = await cloned.json();
        if (
          json &&
          json.error === "Not Found" &&
          typeof json.path === "string" &&
          json.path.startsWith("api/groups")
        ) {
          _localBackendMissingGroupsRoute = true;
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

export const groupsAPI = {
  /**
   * 创建混合群聊（包含好友与 AI）
   */
  async createGroup({ name, memberUserIds = [], memberAgents = [] }) {
    const res = await requestWithFallback("/api/groups/create", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, memberUserIds, memberAgents }),
    });
    return handleResponse(res);
  },

  /**
   * 获取当前用户参与的群聊列表（带状态，供轮询调度区分 401 暂停与临时错误退避）
   * @returns {Promise<{ status: "ok", groups: any[] } | { status: "auth_required", reason: string } | { status: "error", reason: string }>}
   */
  async fetchGroupsWithStatus() {
    try {
      const res = await requestWithFallback("/api/groups/list");
      if (res.status === 401) {
        return { status: "auth_required", reason: "http_401" };
      }
      if (!res.ok) {
        return { status: "error", reason: `http_${res.status}` };
      }
      const data = await handleResponse(res);
      if (
        data &&
        (data.auth_required === true ||
          data.reason === "unauthenticated" ||
          data.reason === "token_expired")
      ) {
        return { status: "auth_required", reason: data.reason || "unauthenticated" };
      }
      if (data && data.cloud_connected === false) {
        return { status: "error", reason: data.reason || "cloud_disconnected" };
      }
      if (Array.isArray(data?.groups)) {
        return { status: "ok", groups: data.groups, pushActive: Boolean(data?.push_active) };
      }
      return { status: "error", reason: "invalid_payload" };
    } catch (_) {
      return { status: "error", reason: "network_error" };
    }
  },

  /**
   * 获取当前用户参与的群聊列表
   * 返回 null 表示本次拉取失败或云端暂不可用（避免上层误删已有会话）
   */
  async fetchGroups() {
    const result = await this.fetchGroupsWithStatus();
    return result.status === "ok" ? result.groups : null;
  },

  /**
   * 获取指定群详情
   */
  async getGroupDetail(groupId) {
    const res = await requestWithFallback(`/api/groups/${encodeURIComponent(groupId)}`);
    return handleResponse(res);
  },

  /**
   * 邀请好友或加入 AI 到群聊
   */
  async inviteMembers(groupId, { memberUserIds = [], memberAgents = [] }) {
    const res = await requestWithFallback(`/api/groups/${encodeURIComponent(groupId)}/invite`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ memberUserIds, memberAgents }),
    });
    return handleResponse(res);
  },

  /**
   * 修改群聊信息（如群聊名称）
   */
  async updateGroup(groupId, { name }) {
    const res = await requestWithFallback(`/api/groups/${encodeURIComponent(groupId)}/update`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    return handleResponse(res);
  },

  /**
   * 退出群聊（同时移除本人拉入该群的 AI；若群主退出则自动移交群主或解散空群）
   */
  async leaveGroup(groupId) {
    const res = await requestWithFallback(`/api/groups/${encodeURIComponent(groupId)}/leave`, {
      method: "POST",
    });
    return handleResponse(res);
  },

  /**
   * 移除群成员或 AI（群主可移除任意成员/AI；普通成员可移除自己的 AI）
   */
  async removeMember(groupId, memberId, { memberType = "user", ownerUserId = null } = {}) {
    const params = new URLSearchParams();
    if (memberType) params.set("member_type", memberType);
    if (ownerUserId) params.set("owner_user_id", ownerUserId);
    const qs = params.toString() ? `?${params.toString()}` : "";
    const res = await requestWithFallback(
      `/api/groups/${encodeURIComponent(groupId)}/members/${encodeURIComponent(memberId)}${qs}`,
      { method: "DELETE" }
    );
    return handleResponse(res);
  },

  /**
   * 群主解散群聊
   */
  async deleteGroup(groupId) {
    const res = await requestWithFallback(`/api/groups/${encodeURIComponent(groupId)}`, {
      method: "DELETE",
    });
    return handleResponse(res);
  },

  /**
   * 宿主审批敏感命令（允许一次 / 拒绝）
   */
  async handleApproval(groupId, approvalId, action) {
    const res = await requestWithFallback(`/api/groups/${encodeURIComponent(groupId)}/tool-approval`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approvalId, action }),
    });
    return handleResponse(res);
  },

  /**
   * 获取群聊子会话（话题 Tab）列表
   */
  async fetchThreads(groupId) {
    const res = await requestWithFallback(`/api/groups/${encodeURIComponent(groupId)}/threads`);
    const data = await handleResponse(res);
    return data.threads || [];
  },

  /**
   * 创建群聊子会话（话题 Tab）
   */
  async createThread(groupId, title = "新对话") {
    const res = await requestWithFallback(`/api/groups/${encodeURIComponent(groupId)}/threads`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    });
    const data = await handleResponse(res);
    return data.thread || null;
  },

  /**
   * 重命名群聊子会话
   */
  async renameThread(groupId, threadId, title) {
    const res = await requestWithFallback(
      `/api/groups/${encodeURIComponent(groupId)}/threads/${encodeURIComponent(threadId)}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title }),
      }
    );
    return handleResponse(res);
  },

  /**
   * 删除群聊子会话
   */
  async deleteThread(groupId, threadId) {
    const res = await requestWithFallback(
      `/api/groups/${encodeURIComponent(groupId)}/threads/${encodeURIComponent(threadId)}`,
      { method: "DELETE" }
    );
    return handleResponse(res);
  },

  /**
   * 查询群聊或好友单聊的历史消息
   */
  async fetchMessages(groupId, limit = 50, before = null, threadId = null) {
    let url = `/api/groups/${encodeURIComponent(groupId)}/messages?limit=${limit}`;
    if (before) url += `&before=${before}`;
    if (threadId && threadId !== "default") {
      url += `&thread_id=${encodeURIComponent(threadId)}`;
    }
    const res = await requestWithFallback(url);
    const data = await handleResponse(res);
    return data.messages || [];
  },

  /**
   * 发送群聊或好友单聊消息
   */
  async sendMessage(groupId, content, extra = {}) {
    const res = await requestWithFallback(`/api/groups/${encodeURIComponent(groupId)}/messages`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content, ...extra }),
    });
    return handleResponse(res);
  },

  /**
   * 标记群聊或好友单聊已读
   */
  async markAsRead(groupId) {
    const res = await requestWithFallback(`/api/groups/${encodeURIComponent(groupId)}/read`, {
      method: "POST",
    });
    return handleResponse(res);
  },

  /**
   * 跨设备领取群聊或好友单聊红包
   */
  async claimRedPacket(groupId, { messageId, redPacketId }) {
    const res = await requestWithFallback(`/api/groups/${encodeURIComponent(groupId)}/red-packets/claim`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messageId, redPacketId }),
    });
    return handleResponse(res);
  },
};

