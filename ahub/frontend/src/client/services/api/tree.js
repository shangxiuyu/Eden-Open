export const treeAPI = {
  async status() {
    const res = await fetch("/api/tree/status");
    return res.json();
  },

  async install() {
    const res = await fetch("/api/tree/install", { method: "POST" });
    return res.json();
  },

  async get() {
    const res = await fetch("/api/tree");
    return res.json();
  },

  async lint() {
    const res = await fetch("/api/tree/lint");
    return res.json();
  },

  async createContextPackage(task, projectName = "", maxChars = 6000, consumer = "") {
    const res = await fetch("/api/tree/context-package", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ task, projectName, maxChars, consumer }),
    });
    return res.json();
  },

  async getFile(path) {
    const query = new URLSearchParams({ path });
    const res = await fetch(`/api/tree/file?${query.toString()}`);
    return res.json();
  },

  async saveFile(path, content) {
    const res = await fetch("/api/tree/file", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path, content }),
    });
    return res.json();
  },

  async createDir(path) {
    const res = await fetch("/api/tree/dir", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
    return res.json();
  },

  async renamePath(path, newName) {
    const res = await fetch("/api/tree/rename", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path, newName }),
    });
    return res.json();
  },

  async deletePath(path) {
    const res = await fetch("/api/tree/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
    return res.json();
  },

  async listSessions() {
    const res = await fetch("/api/tree/sessions");
    return res.json();
  },

  async createDistillRun(roomId, messageLimit = 120, projectName = "") {
    const res = await fetch("/api/tree/distill", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ roomId, messageLimit, projectName }),
    });
    return res.json();
  },

  async applyDistillRun(runId, candidateIds) {
    const res = await fetch(`/api/tree/distill-runs/${encodeURIComponent(runId)}/apply`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ candidateIds }),
    });
    return res.json();
  },

  async listDistillRuns(limit = 30) {
    const res = await fetch(`/api/tree/distill-runs?limit=${limit}`);
    return res.json();
  },

  async getDistillRun(runId) {
    const res = await fetch(`/api/tree/distill-runs/${encodeURIComponent(runId)}`);
    return res.json();
  },

  async rejectDistillCandidates(runId, candidateIds) {
    const res = await fetch(`/api/tree/distill-runs/${encodeURIComponent(runId)}/reject`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ candidateIds }),
    });
    return res.json();
  },

  async getAutoDistillConfig() {
    const res = await fetch("/api/tree/auto-distill/config");
    return res.json();
  },

  async _parseJson(res) {
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    if (!res.ok) {
      return {
        ...(data && typeof data === "object" ? data : {}),
        success: false,
        error: data?.error || data?.detail || res.statusText || `HTTP ${res.status}`,
      };
    }
    return data;
  },

  async updateAutoDistillConfig(config) {
    const res = await fetch("/api/tree/auto-distill/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(config),
    });
    return this._parseJson(res);
  },

  async getAutoDistillStatus(roomId = "") {
    const query = roomId ? `?roomId=${encodeURIComponent(roomId)}` : "";
    const res = await fetch(`/api/tree/auto-distill/status${query}`);
    return this._parseJson(res);
  },

  async listAutoDistillHistory(limit = 30) {
    const res = await fetch(`/api/tree/auto-distill/history?limit=${limit}`);
    return this._parseJson(res);
  },

  async triggerAutoDistill(roomId = "") {
    const res = await fetch("/api/tree/auto-distill/trigger", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(roomId ? { roomId } : {}),
    });
    return this._parseJson(res);
  },

  async reportSessionFocus(activeSessionId, previousSessionId = null) {
    try {
      const res = await fetch("/api/tree/auto-distill/session-focus", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ activeSessionId, previousSessionId }),
      });
      if (!res.ok) return { success: false };
      return res.json();
    } catch {
      return { success: false };
    }
  },

  async rollbackDistillRun(runId) {
    const res = await fetch("/api/tree/auto-distill/rollback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ runId }),
    });
    return res.json();
  },

  async getUsageSummary() {
    const res = await fetch("/api/tree/usage");
    return res.json();
  },

  async trackRead(path) {
    try {
      const res = await fetch("/api/tree/usage/read", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path }),
      });
      return res.json();
    } catch {
      return { success: false };
    }
  },

  async clearReview(path) {
    const res = await fetch("/api/tree/usage/clear-review", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
    return res.json();
  },

  async getGitSyncConfig() {
    const res = await fetch("/api/tree/git-sync/config");
    return res.json();
  },

  async updateGitSyncConfig(payload) {
    const res = await fetch("/api/tree/git-sync/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return res.json();
  },

  async testGitSync() {
    const res = await fetch("/api/tree/git-sync/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    });
    return res.json();
  },

  async triggerGitSync() {
    const res = await fetch("/api/tree/git-sync/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    });
    return res.json();
  },
};


