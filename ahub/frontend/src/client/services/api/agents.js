/**
 * Agents API Service
 */

const API_BASE = "/api";

async function readJsonResponse(response) {
    const body = await response.text();
    if (!body.trim()) return {};
    try {
        return JSON.parse(body);
    } catch {
        return { error: `服务器返回了无效响应（HTTP ${response.status}）` };
    }
}

export const agentsAPI = {
    /**
     * 获取 Agent 列表
     */
    async list() {
        const response = await fetch(`${API_BASE}/agents`);
        const data = await readJsonResponse(response);
        if (!response.ok) {
            throw new Error(data.detail || data.error || "Failed to fetch agents");
        }
        return Array.isArray(data) ? data : [];
    },

    /**
     * 创建 Agent
     * @param {Object} agentConfig
     */
    async create(agentConfig) {
        const response = await fetch(`${API_BASE}/agents`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
            },
            body: JSON.stringify(agentConfig),
        });

        const data = await readJsonResponse(response);
        if (!response.ok) {
            const error = data;
            throw new Error(error.detail || error.error || "Failed to create agent");
        }

        if (!data || Object.keys(data).length === 0) {
            throw new Error("创建服务未返回结果，请确认本地后端正在运行");
        }
        return data;
    },

    /**
     * 用配对码认领一个已自助连接的 Agent，绑定到当前账号。
     * The global fetch interceptor attaches the Bearer token, so the server
     * binds ownership to the logged-in user.
     * @param {string} code 配对码（agent 连接时打印 / 二维码）
     */
    async pair(code) {
        const response = await fetch(`${API_BASE}/agents/pair`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ code }),
        });
        const data = await response.json();
        if (!response.ok || data.success === false) {
            throw new Error(data.error || "配对失败");
        }
        return data;
    },

    /**
     * 删除 Agent
     * @param {string} agentId
     */
    async delete(agentId) {
        const response = await fetch(`${API_BASE}/agents/${agentId}`, {
            method: "DELETE",
        });

        if (!response.ok) {
            const error = await response.json().catch(() => ({}));
            throw new Error(error.error || "Failed to delete agent");
        }

        const data = await response.json();
        if (data && data.success === false) {
            throw new Error(data.error || "Failed to delete agent");
        }
        return data;
    },

    /**
     * 安装 Agent
     * @param {string} agentId
     */
    async install(agentId) {
        const response = await fetch(`${API_BASE}/agents/${agentId}/install`, {
            method: "POST",
        });

        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.error || "Failed to install agent");
        }

        return response.json();
    },

    async updateProfile(agentId, profile) {
        const response = await fetch(`${API_BASE}/agents/${encodeURIComponent(agentId)}/profile`, {
            method: "PATCH",
            headers: {
                "Content-Type": "application/json",
            },
            body: JSON.stringify(profile),
        });

        if (!response.ok) {
            const error = await response.json().catch(() => ({}));
            throw new Error(error.error || "Failed to update agent profile");
        }

        const data = await response.json();
        if (data && data.success === false) {
            throw new Error(data.error || "Failed to update agent profile");
        }
        return data;
    },

    async updateModel(agentId, { llm_config, model }) {
        return this.updateProfile(agentId, { llm_config, model });
    },

    async uploadAvatar(agentId, payload) {
        const response = await fetch(`${API_BASE}/agents/${encodeURIComponent(agentId)}/avatar`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
            },
            body: JSON.stringify(payload),
        });

        if (!response.ok) {
            const error = await response.json().catch(() => ({}));
            throw new Error(error.error || "Failed to upload avatar");
        }

        const data = await response.json();
        if (data && data.success === false) {
            throw new Error(data.error || "Failed to upload avatar");
        }
        return data;
    },

    /**
     * 首次进入时自动入驻本地已检测到、用户还没有的内置 agent（按 name 去重，
     * 入驻进既有 Agent 网格，无独立 UI）
     */
    async syncBuiltins() {
        const response = await fetch(`${API_BASE}/agents/builtin/sync`, {
            method: "POST",
        });
        if (!response.ok) {
            throw new Error("Failed to sync built-in agents");
        }
        return response.json();
    },

    /**
     * 拉取 Eden 官方支持的本地 Agent 目录（带本机状态：是否已连接 / 本地是否检测到 / 安装提示）
     */
    async listBuiltins() {
        const response = await fetch(`${API_BASE}/agents/builtin`);
        if (!response.ok) {
            throw new Error("Failed to list built-in agents");
        }
        return response.json();
    },

    /**
     * 把某个目录里的内置 Agent 显式连接进来（按 catalog key）
     * @param {string} key
     */
    async connectBuiltin(key) {
        const response = await fetch(`${API_BASE}/agents/builtin/${encodeURIComponent(key)}/connect`, {
            method: "POST",
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok || data.success === false) {
            throw new Error(data.error || "Failed to connect built-in agent");
        }
        return data;
    },

    /**
     * 一键安装某个本地未检测到的内置 Agent（按 catalog key），成功后自动连接。
     * 安装可能耗时较久（npm/curl），调用方应给足超时与「安装中」态。
     * @param {string} key
     */
    async installBuiltin(key) {
        const response = await fetch(`${API_BASE}/agents/builtin/${encodeURIComponent(key)}/install`, {
            method: "POST",
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok || data.success === false) {
            throw new Error(data.error || "Failed to install built-in agent");
        }
        return data;
    },

    /**
     * 查询某个内置 Agent 的安装进度。
     * @param {string} key
     */
    async getInstallProgress(key) {
        try {
            const response = await fetch(`${API_BASE}/agents/builtin/${encodeURIComponent(key)}/progress`);
            if (!response.ok) return null;
            return await response.json();
        } catch (_) {
            return null;
        }
    },
};
