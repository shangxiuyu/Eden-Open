export const aiHeartbeatAPI = {
  async get() {
    const res = await fetch("/api/ai-heartbeat");
    return res.json();
  },

  async update(payload) {
    const res = await fetch("/api/ai-heartbeat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return res.json();
  },
};
