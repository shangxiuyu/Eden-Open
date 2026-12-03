const MINI_PROGRAM_ICON_PALETTES = [
  ["#F3E5D8", "#9F6F4D"],
  ["#DCEFE8", "#4F8E78"],
  ["#DFEAF6", "#5C7FA8"],
  ["#F2DFE4", "#A76474"],
  ["#E9E1F2", "#7D68A5"],
  ["#E5EED7", "#6F8947"],
  ["#F0E5C9", "#937642"],
  ["#DCEEF3", "#4F8C9B"]
];

const checksum = (seed: string) =>
  Array.from(seed || "A").reduce((sum, char, index) => sum + (index + 1) * char.charCodeAt(0), 0) || 1;

export const isMiniProgramImageIcon = (icon?: unknown): icon is string =>
  typeof icon === "string" && /^(https?:|\/|data:image)/.test(icon);

const isLegacyGeneratedIcon = (icon?: unknown) =>
  typeof icon === "string" &&
  icon.startsWith("data:image/svg+xml,") &&
  (icon.includes("M20%2030.5%2048%2014") ||
    icon.includes("M20 30.5 48 14") ||
    icon.includes("M48%2024v9M48%2063v9") ||
    icon.includes("M48 24v9M48 63v9"));

const miniProgramAssetIcon = (appId?: string, icon?: unknown) => {
  if (!appId || typeof icon !== "string") return "";
  const cleanIcon = icon.trim();
  if (!cleanIcon || cleanIcon.includes(":") || cleanIcon.startsWith("//")) return "";
  if (cleanIcon.startsWith("/")) return "";
  const normalizedIcon = cleanIcon.replace(/^\.?\//, "");
  if (!normalizedIcon || normalizedIcon.startsWith("../")) return "";
  const mpPrefix = `mp/${appId}/`;
  if (normalizedIcon === `mp/${appId}` || normalizedIcon.startsWith(mpPrefix)) {
    return `/${normalizedIcon}`;
  }
  return `/mp/${encodeURIComponent(appId)}/${normalizedIcon}`;
};


const knownMiniProgramIcon = (appId?: string) => {
  const normId = (appId || "").toLowerCase();
  if (normId === "doc" || normId === "word") return "/mp/doc/assets/icon.svg";
  if (normId === "sheet" || normId === "excel") return "/mp/sheet/assets/icon.svg";
  if (normId === "slide" || normId === "ppt") return "/mp/slide/assets/icon.svg";
  if (normId === "excalidraw") return "/mp/excalidraw/assets/icon.png";
  if (normId === "ipage") return "/mp/ipage/assets/ipage.png";
  if (normId === "calendar") return "/mp/calendar/assets/calendar-icon.svg";
  if (normId === "feedflow") return "/mp/feedflow/assets/icon.svg";
  if (normId === "open-connector" || normId === "oomol") return "/mp/open-connector/assets/icon.svg";
  if (normId === "feishu-drive" || normId === "feishu") return "/icons/feishu.svg";
  if (normId === "content-publisher" || normId === "suhe-studio") return "/mp/content-publisher/assets/icon.png";
  return "";
};

export const defaultMiniProgramIcon = (appId?: string, name?: string) => {
  const seed = `${appId || ""}:${name || ""}`;
  const total = checksum(seed);
  const [bg, text] = MINI_PROGRAM_ICON_PALETTES[total % MINI_PROGRAM_ICON_PALETTES.length];
  const rawLetter = (name || appId || "A").trim().slice(0, 1).toUpperCase() || "A";
  const letter = rawLetter.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 96 96">
<rect width="96" height="96" rx="24" fill="${bg}"/>
<text x="48" y="60" text-anchor="middle" font-family="Inter, PingFang SC, Hiragino Sans GB, Arial, sans-serif" font-size="34" font-weight="700" fill="${text}">${letter}</text>
</svg>`;
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
};

/**
 * Swap in the generated avatar when the icon asset does not resolve.
 *
 * An icon ships inside the app's own package, so it only exists once the app is
 * on disk. The store lists apps the user has not acquired yet, where the known
 * icon path is a guaranteed 404 -- so every icon render needs this.
 */
export const miniProgramIconOnError = (app: any) => (event: { currentTarget: HTMLImageElement }) => {
  const fallback = defaultMiniProgramIcon(app?.id, app?.name);
  if (event.currentTarget.src !== fallback) event.currentTarget.src = fallback;
};

export const miniProgramIconSrc = (app: any) => {
  const icon = app?.icon || app?.logo;
  const assetIcon = miniProgramAssetIcon(app?.id, icon);
  const knownIcon = knownMiniProgramIcon(app?.id);
  if (assetIcon) return assetIcon;
  if (knownIcon && (!isMiniProgramImageIcon(icon) || isLegacyGeneratedIcon(icon) || icon.startsWith("data:image/svg+xml,"))) {
    return knownIcon;
  }
  return isMiniProgramImageIcon(icon) && !isLegacyGeneratedIcon(icon)
    ? icon
    : knownIcon || defaultMiniProgramIcon(app?.id, app?.name);
};
