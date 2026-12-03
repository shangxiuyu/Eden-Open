/**
 * [INPUT]: 全局 fetch（authStore.installAuthFetch 已为 /api/* 注入鉴权）
 * [OUTPUT]: modelsAPI.listProviderModels —— 拉取某 provider 的实时模型目录
 * [POS]: services/api 的模型目录服务
 * [PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
 */

const API_BASE = "/api";

export const modelsAPI = {
  /**
   * 从厂商 /models 端点拉取实时模型列表。
   * @param {Object} args
   * @param {string} args.provider 前端 provider id（openai/claude/deepseek/...）
   * @param {string} [args.baseUrl] 覆盖 Base URL（编辑已配置项时传入）
   * @param {string} [args.apiKey]  覆盖 API Key（不传则后端复用已配置的同 provider key）
   * @returns {Promise<{status:string, models:Array<{id:string,name:string}>, detail:string}>}
   */
  async listProviderModels({ provider, baseUrl, apiKey } = {}) {
    const response = await fetch(`${API_BASE}/llm/models`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider, baseUrl, apiKey }),
    });
    if (!response.ok) {
      return { status: "error", models: [], detail: `HTTP ${response.status}` };
    }
    return response.json();
  },
};
