/**
 * MODEL_PROVIDERS: 每个提供商的元信息 + 模型版本兜底列表。
 *
 * 注意：版本列表现以「实时目录」为准——配置密钥后，模型页打开配置弹窗会调
 * 后端 /api/llm/models 拉取厂商 /models 的实时型号，拉到即覆盖以下静态列表。
 * 因此下面这份仅作离线/未配置时的兜底，无需也无法保证时刻最新（2026-06 更新）。
 */
export const EDEN_OFFICIAL_PROVIDER = {
  id: "eden",
  name: "Eden 官方内置大模型",
  isOfficial: true,
  requiresApiKey: false,
  description: "官方原生内置 · 免配置密钥 · 开箱即用 · 由 Eden Token 钱包驱动",
  defaultModel: "eden-main",
  // 两个档位，按「强度 + 成本」分，不按任务类型分：同一档位服务所有任务，
  // 用户要选的是愿意花多少钱，不是「这算代码还是算写作」。
  // rate 是相对极速版的成本倍数（4:1 输入输出混合），不是内部计费系数。
  versions: [
    { id: "eden-flash", name: "Eden 极速版", rate: "1x", tag: "节能首选", description: "快而省 · 不开思考 · 日常对话与多步 agent 任务" },
    { id: "eden-main", name: "Eden 主力版", rate: "≈4x", tag: "全能推荐", description: "长文创作 · 方案研判 · 开启思考 · 复杂 agent 任务" },
  ],
};

export const MODEL_PROVIDERS = [
  EDEN_OFFICIAL_PROVIDER,
  {
    id: "openai",
    name: "OpenAI",
    description: "GPT-4o / GPT-4.1 / o3 / o4-mini 等旗舰模型",
    baseUrl: "https://api.openai.com/v1",
    defaultModel: "gpt-4o",
    versions: [
      { id: "gpt-4o", name: "GPT-4o" },
      { id: "gpt-4o-mini", name: "GPT-4o mini" },
      { id: "gpt-4.1", name: "GPT-4.1 (1M context)" },
      { id: "gpt-4.1-mini", name: "GPT-4.1 mini" },
      { id: "o3", name: "o3 (Reasoning)" },
      { id: "o3-mini", name: "o3-mini (Reasoning)" },
      { id: "o4-mini", name: "o4-mini (Reasoning)" },
      { id: "o3-pro", name: "o3-pro" },
    ],
  },
  {
    id: "claude",
    name: "Anthropic Claude",
    description: "Claude 4 Opus / Sonnet / Haiku 系列",
    baseUrl: "https://api.anthropic.com/v1",
    defaultModel: "claude-sonnet-4-6",
    versions: [
      { id: "claude-opus-4-6", name: "Claude Opus 4.6 (最强)" },
      { id: "claude-sonnet-4-6", name: "Claude Sonnet 4.6 (推荐)" },
      { id: "claude-haiku-4-5-20251001", name: "Claude Haiku 4.5 (快速)" },
      { id: "claude-opus-4-5-20251101", name: "Claude Opus 4.5" },
      { id: "claude-3-7-sonnet-latest", name: "Claude 3.7 Sonnet" },
      { id: "claude-3-5-sonnet-latest", name: "Claude 3.5 Sonnet" },
    ],
  },
  {
    id: "deepseek",
    name: "DeepSeek",
    description: "DeepSeek V4 Pro / Flash 模型",
    baseUrl: "https://api.deepseek.com/v1",
    defaultModel: "deepseek-v4-flash",
    // 官方端点当前只接受以下两个 V4 型号。
    versions: [
      { id: "deepseek-v4-pro", name: "DeepSeek V4 Pro" },
      { id: "deepseek-v4-flash", name: "DeepSeek V4 Flash (快速)" },
    ],
  },
  {
    id: "google",
    name: "Google Gemini",
    description: "Gemini 2.5 Pro / Flash 系列",
    baseUrl: "https://generativelanguage.googleapis.com/v1beta/openai",
    defaultModel: "gemini-2.5-flash",
    versions: [
      { id: "gemini-2.5-pro", name: "Gemini 2.5 Pro (最强)" },
      { id: "gemini-2.5-flash", name: "Gemini 2.5 Flash (推荐)" },
      { id: "gemini-2.5-flash-lite", name: "Gemini 2.5 Flash-Lite (速度最快)" },
      { id: "gemini-2.0-flash", name: "Gemini 2.0 Flash" },
      { id: "gemini-2.0-flash-lite", name: "Gemini 2.0 Flash-Lite" },
    ],
  },
  {
    id: "moonshot",
    name: "Moonshot Kimi",
    description: "Kimi K2.5 / K2 Thinking 系列",
    baseUrl: "https://api.moonshot.cn/v1",
    defaultModel: "kimi-k2.5",
    versions: [
      { id: "kimi-k2.5", name: "Kimi K2.5 (最新)" },
      { id: "kimi-k2-thinking", name: "Kimi K2 Thinking (推理)" },
      { id: "kimi-k2-thinking-turbo", name: "Kimi K2 Thinking Turbo" },
      { id: "kimi-k2-0905-preview", name: "Kimi K2 0905 Preview" },
      { id: "moonshot-v1-128k", name: "Moonshot v1 128k" },
    ],
  },
  {
    id: "qwen",
    name: "通义千问 Qwen",
    description: "Qwen3.8 / Qwen3.7 / Qwen3 Max 系列",
    baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    defaultModel: "qwen3.8-plus",
    versions: [
      { id: "qwen3.8-max", name: "Qwen3.8 Max (最强旗舰)" },
      { id: "qwen3.8-plus", name: "Qwen3.8 Plus (推荐主力)" },
      { id: "qwen3.8-coder", name: "Qwen3.8 Coder (代码专家)" },
      { id: "qwen3.7-plus", name: "Qwen3.7 Plus" },
      { id: "qwen3.7-turbo", name: "Qwen3.7 Turbo (极速轻量)" },
      { id: "qwen3-max", name: "Qwen3 Max" },
      { id: "qwen3-plus", name: "Qwen3 Plus" },
    ],
  },
  {
    id: "minimax",
    name: "MiniMax",
    description: "MiniMax M 系列 (M3/M2.7/M2.5) 旗舰模型",
    baseUrl: "https://api.minimax.chat/v1",
    defaultModel: "MiniMax-M2.7",
    // 经 /models 实测确认的目录；实时拉取可覆盖。
    versions: [
      { id: "MiniMax-M3", name: "MiniMax M3 (最新)" },
      { id: "MiniMax-M2.7", name: "MiniMax M2.7 (推荐)" },
      { id: "MiniMax-M2.7-highspeed", name: "MiniMax M2.7 高速" },
      { id: "MiniMax-M2.5", name: "MiniMax M2.5" },
      { id: "MiniMax-M2.5-highspeed", name: "MiniMax M2.5 高速" },
      { id: "MiniMax-M2.1", name: "MiniMax M2.1" },
      { id: "MiniMax-M2", name: "MiniMax M2" },
    ],
  },
  {
    id: "openrouter",
    name: "OpenRouter",
    description: "聚合数百个模型，一个 Key 通行",
    baseUrl: "https://openrouter.ai/api/v1",
    defaultModel: "anthropic/claude-sonnet-4-6",
    versions: [
      { id: "anthropic/claude-opus-4-6", name: "Claude Opus 4.6" },
      { id: "anthropic/claude-sonnet-4-6", name: "Claude Sonnet 4.6" },
      { id: "openai/gpt-4.1", name: "GPT-4.1" },
      { id: "openai/o3", name: "OpenAI o3" },
      { id: "openai/o4-mini", name: "OpenAI o4-mini" },
      { id: "google/gemini-2.5-pro", name: "Gemini 2.5 Pro" },
      { id: "google/gemini-2.5-flash", name: "Gemini 2.5 Flash" },
      { id: "deepseek/deepseek-r1", name: "DeepSeek R1" },
      { id: "deepseek/deepseek-chat-v3-0324", name: "DeepSeek V3" },
      { id: "meta-llama/llama-3.3-70b-instruct", name: "Llama 3.3 70B" },
    ],
  },
  {
    id: "ollama",
    name: "Ollama (本地模型)",
    description: "在本机运行的开源模型",
    baseUrl: "http://localhost:11434/v1",
    defaultModel: "llama3.1:8b",
    requiresApiKey: false,
    versions: [
      { id: "deepseek-r1:14b", name: "DeepSeek R1 14B" },
      { id: "deepseek-r1:32b", name: "DeepSeek R1 32B" },
      { id: "qwen3:14b", name: "Qwen3 14B" },
      { id: "llama3.1:8b", name: "Llama 3.1 8B" },
      { id: "gemma3:12b", name: "Gemma 3 12B" },
      { id: "mistral:7b", name: "Mistral 7B" },
    ],
  },
  {
    id: "custom",
    name: "自定义 (Custom)",
    description: "任意 OpenAI 兼容的 API",
    baseUrl: "",
    defaultModel: "",
    requiresApiKey: true,
    versions: [],
  },
];

// 兼容旧版 MODEL_PRESETS 的别名（用于下拉预设选择）
export const MODEL_PRESETS = Object.fromEntries(
  MODEL_PROVIDERS.filter(p => p.id !== "custom").map(p => [
    p.id,
    p.versions.map(v => ({ id: v.id, name: v.name, provider: p.id, baseUrl: p.baseUrl }))
  ])
);
