async function parseJsonResponse(res) {
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(data?.error || `HTTP ${res.status}`);
  }
  return data;
}

export const aiHeartbeatAPI = {
  async get() {
    const res = await fetch("/api/ai-heartbeat");
    return parseJsonResponse(res);
  },

  async update(payload) {
    const res = await fetch("/api/ai-heartbeat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return parseJsonResponse(res);
  },
};
