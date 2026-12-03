/**
 * Storefront data for the mini-program market.
 *
 * Two sources are merged:
 *
 *  1. The published catalog -- `downloads/miniprograms/catalog.json` on the
 *     cloud mount, served via `GET /api/miniprograms/store`. It owns *which*
 *     apps the store offers. Publishing an app there makes it show up here
 *     without a frontend release.
 *  2. STORE_LISTINGS below -- the storefront-only extras no app package
 *     carries: rating, download count, category, marketing summary, screenshots
 *     and the exposed action list.
 *
 * A listing always wins for the fields it defines, so reshuffling the catalog
 * never silently rewrites copy that lives here. Apps that are published but
 * have no listing still render, with defaults. When the catalog is unreachable
 * the listings alone are the store, so the tab is never empty.
 */

export interface StoreScreenshot {
  id: string;
  title: string;
  caption: string;
  /** Explicit image URL; otherwise /mp/<appId>/assets/<id>.png is assumed. */
  image?: string;
}

export interface StoreAction {
  name: string;
  description: string;
}

/** Storefront extras, keyed by appId. Identity fields double as the offline fallback. */
export interface StoreListing {
  summary?: string;
  category?: string;
  downloads?: string;
  rating?: number;
  screenshots?: StoreScreenshot[];
  actions?: StoreAction[];
  name?: string;
  version?: string;
  description?: string;
  author?: string;
  tags?: string[];
  /** Hosted app: opened at entryUrl rather than downloaded. */
  remote?: boolean;
  entryUrl?: string;
  builtin?: boolean;
  icon?: string;
}

/** One entry of the published catalog. Only the fields the store reads. */
export interface StoreCatalogItem {
  appId?: string;
  id?: string;
  name?: unknown;
  version?: unknown;
  description?: unknown;
  author?: string | { name?: string; userId?: string };
  tags?: unknown;
  entryUrl?: unknown;
  icon?: unknown;
  /** Absent for a hosted app: there is no package because nothing is downloaded. */
  package?: { url?: unknown } | null;
}

/** A fully-populated card, safe to render without further guards. */
export interface StoreApp {
  id: string;
  name: string;
  version: string;
  description: string;
  summary: string;
  category: string;
  tags: string[];
  author: string;
  downloads: string;
  rating: number;
  screenshots: StoreScreenshot[];
  actions: StoreAction[];
  /** Hosted app: acquiring it adds a shortcut, it does not download a package. */
  remote: boolean;
  entryUrl: string;
  builtin: boolean;
  icon?: string;
}

/** Apps with no listing land here, which is outside the base set so it becomes a tab of its own. */
export const DEFAULT_STORE_CATEGORY = "其他";
const BASE_STORE_CATEGORIES = ["全部", "创作设计", "数据分析", "开发工具", "Agent 协作"];

const catalogAuthor = (author: StoreCatalogItem["author"]): string =>
  (typeof author === "string" ? author : author?.name) || "";

/**
 * The catalog is remote data. Rendering an object where a string is expected
 * throws React #31 and takes the whole pane down with it, so every text field
 * is coerced rather than trusted.
 */
const asText = (value: unknown): string => (typeof value === "string" ? value : "");

/**
 * Catalog tags are app.json `scenarios`, which are objects ({id, title, …})
 * rather than strings, so pull the display title out of each.
 */
const catalogTags = (tags: unknown): string[] => {
  if (!Array.isArray(tags)) return [];
  return tags
    .map((tag) => {
      if (typeof tag === "string") return tag;
      if (tag && typeof tag === "object") return asText((tag as { title?: unknown }).title) || asText((tag as { name?: unknown }).name);
      return "";
    })
    .filter((tag) => tag.trim() !== "");
};

export const STORE_LISTINGS: Record<string, StoreListing> = {
  doc: {
    name: "Word",
    version: "3.1.0",
    builtin: true,
    description:
      "公文与方案撰写工作台。基于工业级 Quill 2.0 富文本排版引擎，支持多级标题大纲、公文段落格式、代码块与引用，随时沉浸式起草与导出。",
    summary: "适合撰写立项方案、白皮书、团队规范公文与工作汇报。",
    category: "创作设计",
    tags: ["公文", "富文本", "方案撰写", "A4排版"],
    author: "AHub Office Team",
    downloads: "15.9k",
    rating: 4.9,
    screenshots: [
      { id: "doc-format", title: "标准公文排版", caption: "多级标题、项目编号与段落对齐，符合办公公文规范。" },
      { id: "doc-editor", title: "沉浸式编辑", caption: "类似飞书/Notion 的顺滑编辑体验，支持撤销重做。" },
      { id: "doc-ai", title: "AI 智能润色", caption: "智能体可以直接续写章节、全量排版或起草方案通知。" }
    ],
    actions: [
      { name: "create_document", description: "新建一篇 Word 公文方案" },
      { name: "append_document_content", description: "向当前公文追加或润色内容" }
    ]
  },
  sheet: {
    name: "Excel",
    version: "3.2.0",
    builtin: true,
    description:
      "现代电子表格与数据计算工作台。内置 400+ 工业级公式引擎、多单元格合并、拖拽填充柄与离线秒开，深度支持 Agent 智能填表与财务测算。",
    summary: "适合财务报表、经营数据统计、公式计算与本地 XLSX 导入导出。",
    category: "数据分析",
    tags: ["表格", "数据分析", "公式计算", "导出XLSX"],
    author: "AHub Office Team",
    downloads: "18.6k",
    rating: 4.9,
    screenshots: [
      { id: "sheet-calc", title: "400+ 工业级公式", caption: "SUM, AVERAGE, VLOOKUP 等公式实时计算与填充。" },
      { id: "sheet-merge", title: "多单元格合并与样式", caption: "框选区域一键合并居中，货币/百分比格式化。" },
      { id: "sheet-ai", title: "AI 协作填表", caption: "Agent 可根据指令自动生成二维报表并持久化存储。" }
    ],
    actions: [
      { name: "create_spreadsheet", description: "新建并初始化一个多工作表电子表格" },
      { name: "update_sheet_cells", description: "批量写入或更新单元格数据" }
    ]
  },
  slide: {
    name: "PPT",
    version: "3.0.5",
    builtin: true,
    description:
      "现代演示文稿与幻灯片工坊。16:9 高清宽屏画布，包含缩略图导航、演讲者私密备忘录与全屏放映模式，让商业路演与方案汇报更加出彩。",
    summary: "适合商业发布会、产品路演、述职汇报与方案演示。",
    category: "Agent 协作",
    tags: ["幻灯片", "16:9", "演讲备忘", "全屏放映"],
    author: "AHub Office Team",
    downloads: "14.3k",
    rating: 4.8,
    screenshots: [
      { id: "slide-canvas", title: "16:9 现代宽屏", caption: "高清幻灯片画布，支持多种版式切换。" },
      { id: "slide-notes", title: "演讲者备忘录", caption: "为每一页配备独立演讲备忘，演讲时从容不迫。" },
      { id: "slide-play", title: "一键全屏放映", caption: "按 F5 或点击放映按钮进入全屏演示模式。" }
    ],
    actions: [
      { name: "create_presentation", description: "新建一套商业演示文稿" },
      { name: "add_slide_page", description: "追加单页幻灯片" }
    ]
  },
  excalidraw: {
    name: "Excalidraw 白板",
    version: "2.0.0",
    builtin: true,
    description:
      "多画布手绘风白板：AI 可以创建多张互相独立、可命名的画布（架构图/流程图/示意图各画各的），实时展示在用户界面上，用户能在画布上手动编辑，AI 随后可读回改动；用户可在小程序里的列表切换/新建/删除画布。",
    summary: "适合系统架构设计、业务流程图梳理、产品脑暴与手绘图解。",
    category: "创作设计",
    tags: ["白板", "流程图", "架构图", "Excalidraw", "手绘风"],
    author: "AHub Design Team",
    downloads: "22.1k",
    rating: 4.9,
    screenshots: [
      { id: "excalidraw-scene", title: "手绘风架构设计", caption: "支持自由手绘、形状连接、文字与颜色标注。" },
      { id: "excalidraw-multi", title: "多画布独立管理", caption: "多个主题各建独立画布，随时切换查看与修改。" },
      { id: "excalidraw-ai", title: "AI 实时画图协作", caption: "Agent 通过原子化 API 实时绘制精准系统流程图。" }
    ],
    actions: [
      { name: "create_scene", description: "原子地创建一张命名画布并写入场景" },
      { name: "list_boards", description: "列出所有已存在的画布" },
      { name: "get_scene", description: "读取某张画布当前的图形元素" }
    ]
  },
  ipage: {
    name: "iPage 卡片笔记",
    version: "1.0.0",
    builtin: true,
    description:
      "人与 AI 共用的可视化白板：AI 通过接口加卡片、连线、打标签、建分组框、分板整理，用户在完整的 iPage 白板界面上实时看到并可继续手动编辑（拖拽、富文本、翻面、分组框），AI 随后能读回用户的改动。",
    summary: "适合深度知识沉淀、灵感卡片脑暴、概念关联与多维白板整理。",
    category: "创作设计",
    tags: ["卡片笔记", "知识库", "多维白板", "双链笔记"],
    author: "AHub Knowledge Team",
    downloads: "11.7k",
    rating: 4.8,
    screenshots: [
      { id: "ipage-cards", title: "多维卡片排布", caption: "卡片富文本、自由拖拽、分组框与网格磁吸。" },
      { id: "ipage-flip", title: "卡片正反双面", caption: "支持翻面记录背面详情，适合抽认卡与背诵记忆。" },
      { id: "ipage-ai", title: "AI 知识库整理", caption: "智能体自动分析关联并生成思维导图式卡片集群。" }
    ],
    actions: [
      { name: "create_board", description: "新建一块知识白板" },
      { name: "list_boards", description: "列出所有知识白板" }
    ]
  },
  calendar: {
    name: "日历",
    version: "1.0.0",
    builtin: true,
    description:
      "AHub 智能人机协同日历与时间管理中枢。支持公历/农历/节假日视图、周时间块排程、待办时间块（Time-blocking）、多 Agent 与人双角色分工，AI 自动执行与交付产物归档。",
    summary: "适合个人日程管理、多 Agent 任务排期、项目节点追踪与自动化汇报。",
    category: "开发工具",
    tags: ["日历", "日程管理", "时间块", "Agent排期", "农历节假日"],
    author: "AHub Productivity Team",
    downloads: "16.4k",
    rating: 4.9,
    screenshots: [
      { id: "calendar-view", title: "月/周/日多维视图", caption: "公历农历合一，节假日标注清晰，支持拖拽调整时间块。" },
      { id: "calendar-agent", title: "Agent 任务指派", caption: "创建日程指派给指定 AI 执行，自动生成交付物归档。" },
      { id: "calendar-block", title: "高效时间块排程", caption: "Time-blocking 科学规划全天专注时段与待办清单。" }
    ],
    actions: [
      { name: "list_events", description: "查询指定日期的日程事项与任务" },
      { name: "create_event", description: "添加新日程或派发 AI 任务" }
    ]
  },
  feedflow: {
    name: "FeedFlow 智阅流",
    version: "1.0.0",
    builtin: true,
    description:
      "AHub 智能信息聚合与 RSS 情报中心。以 Follow 现代美学为范本，内置 AI 前沿、GitHub Trending、开源技术、效率工具与商业快讯精选源；支持文章 30 秒 AI 核心要点速读 (TL;DR) 与每日情报早报。",
    summary: "适合科技资讯追踪、GitHub 热门开源嗅探、行业研报速读与定制 RSS 订阅。",
    category: "Agent 协作",
    tags: ["RSS", "信息流", "AI速读", "GitHub Trending", "每日早报"],
    author: "AHub Intelligence Team",
    downloads: "19.8k",
    rating: 4.9,
    screenshots: [
      { id: "feedflow-stream", title: "Follow 现代美学阅读流", caption: "多栏目瀑布流，精选海内外顶级科技与 AI 资讯源。" },
      { id: "feedflow-tldr", title: "30秒 AI 要点速读", caption: "每篇文章智能提取核心论点与关键背景，拒绝信息过载。" },
      { id: "feedflow-digest", title: "每日情报早报", caption: "每日清晨汇总过去 24 小时全球科技前沿热点要闻。" }
    ],
    actions: [
      { name: "get_daily_digest", description: "获取每日情报早报" },
      { name: "fetch_articles", description: "查询资讯列表与速读要点" }
    ]
  },
  "open-connector": {
    name: "OOMOL",
    version: "1.2.0",
    builtin: true,
    description:
      "连接 1,500+ 款主流应用（Notion、GitHub、Slack、Gmail、Stripe 等），一键管理 OAuth 授权与 AI 动作权限，让 Eden 智能体具备真实跨应用操作能力。",
    summary: "适合连接与管理 Notion、GitHub、Slack、Gmail、Stripe 等 1,500+ 款主流应用，一键打通 OAuth 鉴权与跨平台 AI 协作执行。",
    category: "Agent 协作",
    tags: ["应用连接", "SaaS", "OAuth 2.1", "Notion", "GitHub", "系统内置"],
    author: "Eden Studio",
    downloads: "24.6k",
    rating: 4.9,
    screenshots: [
      { id: "oomol-connect", title: "1,500+ 款应用连接", caption: "支持 Notion、GitHub、Slack、Gmail 等主流平台的授权与连接管理。" },
      { id: "oomol-notion", title: "Notion 知识库互通", caption: "智能体直接检索页面、提取 Markdown 正文并无缝同步至数字空间。" },
      { id: "oomol-actions", title: "跨应用自动化 Action", caption: "AI 代表用户安全调用已授权动作，打通 GitHub、Linear、Sentry 等工作流。" }
    ],
    actions: [
      { name: "search_notion", description: "在已授权的 Notion 知识库中搜索页面或数据库" },
      { name: "read_notion_page", description: "读取指定 Notion 页面的完整正文内容与结构化 Markdown" },
      { name: "list_connections", description: "查询当前工作区已连接并授权的所有第三方 SaaS / 平台列表" },
      { name: "get_connect_url", description: "为用户生成直达上游官方（Notion、GitHub 等）的 OAuth 授权链接" },
      { name: "run_action", description: "跨应用执行已授权动作（支持 1,500+ 款主流 SaaS 的全部开放动作）" }
    ]
  },
  "feishu-drive": {
    name: "飞书云文档",
    version: "1.0.0",
    remote: true,
    entryUrl: "https://my.feishu.cn/drive/home/",
    description:
      "飞书云文档与协同工作台：查看与编辑个人/团队在线文档、多维表格与知识库。登录态自动持久化，无需重复登录。",
    summary: "适合个人与团队多维表格协作、飞书知识库沉淀与云端文档随时编辑。",
    category: "开发工具",
    tags: ["云端在线", "飞书文档", "多维表格", "知识库"],
    author: "Feishu",
    downloads: "28.5k",
    rating: 4.9,
    screenshots: [
      { id: "feishu-docs", title: "在线文档与多维表格", caption: "在 AHub 内无缝打开飞书文档与知识库，随时协同。" },
      { id: "feishu-sync", title: "免密登录与会话持久化", caption: "一次登录状态自动保留，免去重复鉴权与跳转。" }
    ],
    actions: [{ name: "open_feishu_docs", description: "打开飞书云文档与协同工作台" }],
    icon: "/icons/feishu.svg"
  },
  "content-publisher": {
    name: "Su He Studio",
    version: "1.0.0",
    remote: true,
    entryUrl: "http://47.93.187.177:3401/",
    description:
      "苏鹤个人工作室与 01-06 全模块内容发布与档案维护中心。纯静态数据驱动 (JAMstack + Markdown) 架构，已连通阿里云公网节点与自动化部署流水线。",
    summary: "适合个人作品集展示、文章专栏发布、案头藏品与灵感碎片管理。",
    category: "创作设计",
    tags: ["云端在线", "个人工作室", "内容发布", "JAMstack"],
    author: "Su He",
    downloads: "8.9k",
    rating: 4.8,
    screenshots: [
      { id: "suhe-studio-view", title: "全模块内容专栏", caption: "文章专栏、精选作品、案头藏品与灵感碎片维护。" },
      { id: "suhe-studio-deploy", title: "公网自动化同步", caption: "内容变更自动触发 Git 提交并实时同步上线。" }
    ],
    actions: [
      { name: "publish_article", description: "发布文章专栏与更新 Markdown" },
      { name: "add_stash_item", description: "收录案头藏品与灵感卡片" }
    ]
  },
  "wish-wall": {
    name: "许愿墙",
    version: "1.0.0",
    remote: true,
    entryUrl: "http://47.93.187.177:3403/",
    description:
      "写下心愿挂上书签，与案头同频者一同祈愿留痕。精美东方案头导轨设计，支持9款经典与拟物书签形态（古拙竹简、泥金宣纸、织金燕尾、神社绘马、时光车票等），具备物理音效、动态粒子及本地与后端持久化。",
    summary: "适合写下心愿、挑一枚书签挂上案头轨道，与他人一同祈愿留痕。",
    category: "创作设计",
    tags: ["云端在线", "许愿墙", "东方案头", "书签皮肤"],
    author: "苏河",
    actions: [
      { name: "add_wish", description: "在许愿墙上挂上一枚新心愿签" },
      { name: "list_wishes", description: "查看许愿墙上的所有心愿" }
    ]
  }
};

const buildStoreApp = (id: string, name: string, listing: StoreListing | undefined, source?: Partial<StoreApp>): StoreApp => ({
  id,
  name: listing?.name || name || id,
  version: listing?.version || source?.version || "1.0.0",
  description: listing?.description || source?.description || "",
  summary: listing?.summary || source?.description || "",
  category: listing?.category || DEFAULT_STORE_CATEGORY,
  tags: listing?.tags || source?.tags || [],
  author: listing?.author || source?.author || "",
  downloads: listing?.downloads || "",
  rating: listing?.rating || 0,
  screenshots: listing?.screenshots || [],
  actions: listing?.actions || [],
  // Where a hosted app lives is the catalog's business -- if the cloud moves,
  // following it must not need a frontend release -- so unlike the copy above,
  // the catalog is consulted first here and the listing only stands in when
  // there is no catalog at all.
  remote: source?.remote ?? listing?.remote ?? false,
  entryUrl: source?.entryUrl || listing?.entryUrl || "",
  builtin: listing?.builtin ?? (source as any)?.builtin ?? false,
  icon: listing?.icon || source?.icon || ""
});

/** Merge the published catalog with the local listings. Catalog decides membership. */
export const buildStoreApps = (catalog: StoreCatalogItem[]): StoreApp[] => {
  const seen = new Set<string>();
  const apps: StoreApp[] = [];
  for (const item of catalog) {
    const id = (item.appId || item.id || "").trim();
    if (!id || seen.has(id)) continue;
    seen.add(id);
    apps.push(
      buildStoreApp(id, asText(item.name), STORE_LISTINGS[id], {
        version: asText(item.version),
        description: asText(item.description),
        tags: catalogTags(item.tags),
        author: catalogAuthor(item.author),
        entryUrl: asText(item.entryUrl),
        remote: !asText(item.package?.url),
        icon: asText(item.icon)
      })
    );
  }
  return apps;
};

/** The listings alone, for when the catalog is unset, unreachable or empty. */
export const fallbackStoreApps = (): StoreApp[] =>
  Object.entries(STORE_LISTINGS).map(([id, listing]) => buildStoreApp(id, listing.name || id, listing));

/** Category tabs: the base set plus any category the catalog introduces. */
export const storeCategories = (apps: StoreApp[]): string[] => {
  const extra = apps
    .map((app) => app.category)
    .filter((category) => category && !BASE_STORE_CATEGORIES.includes(category));
  return [...BASE_STORE_CATEGORIES, ...Array.from(new Set(extra))];
};

const parseVersionSegments = (version?: string): number[] | null => {
  const cleaned = String(version || "").trim().replace(/^[vV]/, "");
  if (!cleaned) return null;
  const parts = cleaned.split(".");
  const nums: number[] = [];
  for (const part of parts) {
    if (!/^\d+$/.test(part)) return null;
    nums.push(Number(part));
  }
  return nums;
};

/** Return true when the store catalog offers a strictly newer version than localVersion. */
export const isStoreAppUpdateAvailable = (localVersion?: string, storeVersion?: string): boolean => {
  const localParts = parseVersionSegments(localVersion);
  const storeParts = parseVersionSegments(storeVersion);
  if (!localParts || !storeParts) return false;
  const width = Math.max(localParts.length, storeParts.length);
  for (let i = 0; i < width; i += 1) {
    const l = localParts[i] ?? 0;
    const r = storeParts[i] ?? 0;
    if (r !== l) return r > l;
  }
  return false;
};
