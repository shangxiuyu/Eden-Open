export interface PiPlugin {
  id: string;
  name: string;
  source: string;
  sourceUrl: string;
  category: string;
  summary: string;
  securityNote: string;
  minimumPiVersion: string | null;
  downloads?: string;
  downloadsCount?: number;
  installed: boolean;
  compatible: boolean;
}

export interface PiPluginCatalog {
  piVersion: string;
  packages: PiPlugin[];
  message?: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function stringField(value: Record<string, unknown>, field: string): string {
  if (typeof value[field] !== "string") throw new Error(`Pi 插件接口返回了无效的 ${field}`);
  return value[field];
}

function booleanField(value: Record<string, unknown>, field: string): boolean {
  if (typeof value[field] !== "boolean") throw new Error(`Pi 插件接口返回了无效的 ${field}`);
  return value[field];
}

function parsePlugin(value: unknown): PiPlugin {
  if (!isRecord(value)) throw new Error("Pi 插件接口返回了无效的插件数据");
  const minimumPiVersion = value.minimumPiVersion;
  if (minimumPiVersion !== null && minimumPiVersion !== undefined && typeof minimumPiVersion !== "string") {
    throw new Error("Pi 插件接口返回了无效的最低版本");
  }
  const downloads = typeof value.downloads === "string" ? value.downloads : undefined;
  const downloadsCount = typeof value.downloadsCount === "number" ? value.downloadsCount : undefined;
  return {
    id: stringField(value, "id"),
    name: stringField(value, "name"),
    source: stringField(value, "source"),
    sourceUrl: stringField(value, "sourceUrl"),
    category: stringField(value, "category"),
    summary: stringField(value, "summary"),
    securityNote: stringField(value, "securityNote"),
    minimumPiVersion: minimumPiVersion ?? null,
    downloads,
    downloadsCount,
    installed: booleanField(value, "installed"),
    compatible: booleanField(value, "compatible"),
  };
}

function parseCatalog(value: unknown): PiPluginCatalog {
  if (!isRecord(value) || !Array.isArray(value.packages)) {
    // Older desktop backends route an unknown API path through the SPA fallback
    // with a 200 response. Surface the actionable upgrade path instead of
    // presenting that fallback document as malformed plugin data.
    if (isRecord(value) && (value.error === "Not Found" || value.path === "api/pi/plugins")) {
      throw new Error("当前桌面后端尚未包含 Pi 插件服务。请完全退出并重新启动已更新的 Eden。")
    }
    throw new Error("Pi 插件接口返回了无效的目录数据");
  }
  const message = value.message;
  if (message !== undefined && typeof message !== "string") {
    throw new Error("Pi 插件接口返回了无效的操作信息");
  }
  return {
    piVersion: stringField(value, "piVersion"),
    packages: value.packages.map(parsePlugin),
    ...(message === undefined ? {} : { message }),
  };
}

async function request(path: string, init?: RequestInit): Promise<PiPluginCatalog> {
  const response = await fetch(path, init);
  const body: unknown = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = isRecord(body) && typeof body.detail === "string" ? body.detail : "Pi 插件请求失败";
    throw new Error(detail);
  }
  return parseCatalog(body);
}

export const piPluginsAPI = {
  list: () => request("/api/pi/plugins"),
  install: (packageId: string) => request(`/api/pi/plugins/${encodeURIComponent(packageId)}/install`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirmed: true }),
  }),
  remove: (packageId: string) => request(`/api/pi/plugins/${encodeURIComponent(packageId)}/remove`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirmed: true }),
  }),
  reset: () => request("/api/pi/plugins/reset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirmed: true }),
  }),
};
