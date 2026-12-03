export interface MiniProgramCatalogItem {
  id?: unknown;
  name?: unknown;
  title?: unknown;
}

export const KNOWN_MINI_PROGRAM_TEXT_ALIASES: Record<string, string[]> = {
  calendar: ["日历", "日程"],
  doc: ["Word", "word", "Word文档", "word文档", "智能文档"],
  sheet: ["Excel", "微表格", "表格"],
  slide: ["PPT", "演示文稿", "幻灯片"],
  ipage: ["iPage 卡片笔记", "iPage"],
  excalidraw: ["Excalidraw 白板", "Excalidraw"],
  feedflow: ["FeedFlow 智阅流", "FeedFlow", "情报流"],
  "open-connector": ["OOMOL", "oomol", "应用连接中心", "OpenConnector"],
  "neon-music": ["AI 音乐", "AI 音乐 (Neon Music)", "Neon Music"],
  "agent-layers-app": ["AI 学习助手"],
  "feishu-drive": ["飞书云文档", "飞书文档", "飞书", "飞书工作台"],
};

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null;

const isMiniProgramCatalogItem = (value: unknown): value is MiniProgramCatalogItem =>
  isRecord(value);

const addLabel = (labels: string[], seen: Set<string>, value: unknown) => {
  if (typeof value !== "string") return;
  const label = value.trim();
  if (label.length < 2 || seen.has(label)) return;
  seen.add(label);
  labels.push(label);
};

const addLabelWithVariants = (labels: string[], seen: Set<string>, value: unknown) => {
  if (typeof value !== "string") return;
  const label = value.trim();
  if (!label) return;

  addLabel(labels, seen, label);

  const baseLabel = label
    .replace(/\s*[（(][^）)]*[）)]\s*/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  addLabel(labels, seen, baseLabel);

  for (const match of label.matchAll(/[（(]([^）)]+)[）)]/g)) {
    addLabel(labels, seen, match[1]);
  }
};

export const miniProgramIdOf = (app: MiniProgramCatalogItem): string =>
  typeof app.id === "string" ? app.id.trim() : "";

export const miniProgramTextLabels = (appId: string, app?: MiniProgramCatalogItem): string[] => {
  const seen = new Set<string>();
  const labels: string[] = [];

  addLabelWithVariants(labels, seen, app?.name);
  addLabelWithVariants(labels, seen, app?.title);

  for (const alias of KNOWN_MINI_PROGRAM_TEXT_ALIASES[appId] || []) {
    addLabelWithVariants(labels, seen, alias);
  }

  if (labels.length === 0) addLabel(labels, seen, appId);
  return labels;
};

export const miniProgramsFromApiResponse = (value: unknown): MiniProgramCatalogItem[] => {
  if (!isRecord(value)) return [];
  const apps = value.miniprograms ?? value.apps;
  if (!Array.isArray(apps)) return [];
  return apps.filter(isMiniProgramCatalogItem);
};

export const fetchMiniProgramCatalog = async (signal?: AbortSignal): Promise<MiniProgramCatalogItem[]> => {
  const response = await fetch("/api/miniprograms", { signal });
  if (!response.ok) {
    throw new Error(`Failed to load mini programs: ${response.status}`);
  }
  const data: unknown = await response.json();
  return miniProgramsFromApiResponse(data);
};
