import { fetchCloud, handleCloudResponse as handleResponse } from "./cloudClient";

let _localBackendMissingGroupsRoute = false;

async function requestWithFallback(path, options = {}) {
  // 优先走本地后端代理（复用服务端云端凭证），若本地为旧版缺少 /api/groups 路由再自动回退直连云端
  if (_localBackendMissingGroupsRoute) {
    return fetchCloud(path, options);
  }

  try {
    const localRes = await fetch(path, options);
    if (localRes.status === 405 || localRes.status === 404) {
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
    _localBackendMissingGroupsRoute = true;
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
   * 获取当前用户参与的群聊列表
   */
  async fetchGroups() {
    try {
      const res = await requestWithFallback("/api/groups/list");
      if (!res.ok) {
        return [];
      }
      const data = await handleResponse(res);
      return data.groups || [];
    } catch (_) {
      return [];
    }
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

