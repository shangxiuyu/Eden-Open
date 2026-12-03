/**
 * [INPUT]: localStorage（实时目录缓存）、constants/models.js 的静态兜底版本
 * [OUTPUT]: liveModelKey / loadSavedCatalogs / saveCatalogs / versionsFrom / isLiveEntry
 * [POS]: 模型页与 Agent 详情页共用的「模型版本目录」取数规则
 * [PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
 *
 * 为什么要共用：厂商的真实型号只有实时目录说了算（同一张卡换把 key 就可能换一
 * 整套型号，如 Kimi Code 与 Moonshot 开放平台）。静态列表只是没同步过时的兜底。
 * 两个页面各写一套取数规则时，详情页曾长期只读静态表，列出端点上并不存在的型号，
 * 用户选了还不报错。规则收敛在这里，两处就不会再各自漂移。
 */

export const MODEL_CATALOG_CACHE_KEY = "eden.live-model-catalogs.v1";

/** 缓存条目按 provider + 端点 + 有无 key 分桶：换 key/换端点即换一套型号。 */
export const liveModelKey = (provider, override = {}) => {
  if (!provider) return "";
  return [
    provider.id,
    override.baseUrl || provider.baseUrl || "",
    override.apiKey ? "keyed" : "nokey",
  ].join("|");
};

export const loadSavedCatalogs = () => {
  try {
    const stored = JSON.parse(window.localStorage.getItem(MODEL_CATALOG_CACHE_KEY) || "{}");
    return Object.fromEntries(Object.entries(stored).filter(([, value]) => Array.isArray(value?.models)));
  } catch {
    return {};
  }
};

export const saveCatalogs = (catalogs) => {
  try {
    window.localStorage.setItem(MODEL_CATALOG_CACHE_KEY, JSON.stringify(catalogs));
  } catch {
    // A full or unavailable storage must not prevent model configuration.
  }
};

/** 该条目是否为可用的实时目录（含离线复用的上次同步结果）。 */
export const isLiveEntry = (entry) =>
  (entry?.status === "ok" || entry?.status === "cached") && !!entry.models?.length;

/** 实时目录优先，未同步过才回退静态兜底。 */
export const versionsFrom = (provider, entry) => {
  if (isLiveEntry(entry)) return entry.models;
  if (provider?.versions?.length) return provider.versions;
  if (entry?.status === "ok" && entry.models?.length) return entry.models;
  return [];
};
