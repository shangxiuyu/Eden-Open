import type { AvatarDefinition } from "open-bot-avatar";

export interface BotAvatarPreset {
  id: string;
  name: string;
  label: string;
  color: string;
  definition: AvatarDefinition;
}

export const BOT_AVATAR_URI_PREFIX = "oba://";
export const SECRETARY_WITCH_HAT_AVATAR = "oba://witch-hat?color=%23e11d48";

export const BOT_AVATAR_COLORS = [
  { id: "crimson", name: "魔法红", hex: "#e11d48" },
  { id: "coral", name: "珊瑚橙", hex: "#ff5a36" },
  { id: "amber", name: "琥珀黄", hex: "#f59e0b" },
  { id: "emerald", name: "翡翠绿", hex: "#10b981" },
  { id: "teal", name: "松石青", hex: "#14b8a6" },
  { id: "blue", name: "晴空蓝", hex: "#3b82f6" },
  { id: "indigo", name: "极光紫", hex: "#8b5cf6" },
  { id: "pink", name: "莓果粉", hex: "#ec4899" },
  { id: "slate", name: "曜石灰", hex: "#475569" },
];

/**
 * 20 款高辨识度 3D 剪影预设：
 * 遵循 open-bot-avatar 官方黄金法则 —— 仅通过外轮廓负空间（Negative Space）和真实贯穿孔洞（See-through Holes）
 * 就能在 28px 下被一眼认出，绝不堆砌会被单色填平的内部重叠块。
 */
export const BOT_AVATAR_PRESETS: BotAvatarPreset[] = [
  {
    id: "witch-hat",
    name: "Witch Hat",
    label: "魔法巫师帽",
    color: "#e11d48",
    definition: {
      version: 1,
      id: "witch-hat",
      name: "Witch Hat",
      body: {
        path: "M50 72C72 72 92 75 92 80C92 85 72 87 50 87C28 87 8 85 8 80C8 75 28 72 50 72ZM37 30L63 30Q68 30 68.8 35L77.5 76Q78 80 74 80L26 80Q22 80 22.5 76L31.2 35Q32 30 37 30ZM30.56 38C33 26.5 40 18 52 14C62 10.5 72 9 81 11A3.2 3.2 0 0 1 81 17.4C74 18 69.5 24.5 68.1 31.5L69.44 38Z",
      },
      eyes: { x: 50, y: 54, spacing: 15, scale: 1.05 },
    },
  },
  {
    id: "cat",
    name: "Cat",
    label: "灵动小猫",
    color: "#f59e0b",
    definition: {
      version: 1,
      id: "cat",
      name: "Cat",
      body: {
        path: "M50 23C68 23 82 30 82 45C82 58 68 65 50 65C32 65 18 58 18 45C18 30 32 23 50 23ZM24 42C21 32 20 22 22 15C23 11 26 10 29 12C34 16 39 21 44 28L36 42ZM64 42L56 28C61 21 66 16 71 12C74 10 77 11 78 15C80 22 79 32 76 42ZM38 56L62 56C70 56 74 66 74 76C74 83 70 86 63 86L37 86C30 86 26 83 26 76C26 66 30 56 38 56ZM70 72C77 74 81 70 80 64C79 60 81 57 84 58C87 59 88.5 63 88 68C87 77 80 83 70 81Z",
      },
      eyes: { x: 50, y: 43, spacing: 17, scale: 1.1 },
    },
  },
  {
    id: "bull",
    name: "Bull",
    label: "小牛魔王",
    color: "#e11d48",
    definition: {
      version: 1,
      id: "bull",
      name: "Bull",
      body: {
        path: "M40 28L60 28C70 28 76 36 76 48L76 62C76 74 66 84 50 84C34 84 24 74 24 62L24 48C24 36 30 28 40 28ZM32 40C22 38 15 32 15 24C15 18 18 13 22 10C25 8 28 10 27 13C25 18 24 22 28 26C31 29 36 30 42 30ZM58 30C64 30 69 29 72 26C76 22 75 18 73 13C72 10 75 8 78 10C82 13 85 18 85 24C85 32 78 38 68 40ZM29 55C23 56 17 55 12 52C9 50 8 47 10 45C14 41 22 40 28 42ZM72 42C78 40 86 41 90 45C92 47 91 50 88 52C83 55 77 56 71 55Z",
      },
      eyes: { x: 50, y: 52, spacing: 17, scale: 1.15 },
    },
  },
  {
    id: "bunny",
    name: "Bunny",
    label: "长耳萌兔",
    color: "#ec4899",
    definition: {
      version: 1,
      id: "bunny",
      name: "Bunny",
      body: {
        path: "M50 40C68 40 80 50 80 64C80 78 68 86 50 86C32 86 20 78 20 64C20 50 32 40 50 40ZM30 46C26 36 24 24 26 16C28 10 34 10 37 15C40 22 42 34 42 44ZM58 44C58 34 61 22 66 15C69 10 76 11 76 17C76 25 74 36 70 46Z",
      },
      eyes: { x: 50, y: 62, spacing: 17, scale: 1.15 },
    },
  },
  {
    id: "ghost",
    name: "Ghost",
    label: "波浪小幽灵",
    color: "#8b5cf6",
    definition: {
      version: 1,
      id: "ghost",
      name: "Ghost",
      body: {
        path: "M24 50C24 28 35 12 50 12C65 12 76 28 76 50L77 80C77 85 73 88 68 88C63 88 61 84 59 81C57 84 54 88 50 88C46 88 43 84 41 81C39 84 37 88 32 88C27 88 23 85 23 80Z",
      },
      eyes: { x: 50, y: 42, spacing: 16, scale: 1.15 },
    },
  },
  {
    id: "watering-can",
    name: "Watering Can",
    label: "园艺花洒壶",
    color: "#14b8a6",
    definition: {
      version: 1,
      id: "watering-can",
      name: "Watering Can",
      body: {
        path: "M32 38H62C68 38 71 41 72 47L74 76C74.5 82 70 86 64 86H30C24 86 19.5 82 20 76L22 47C23 41 26 38 32 38ZM23 63C14 63 8.5 57 8.5 48C8.5 37 13 30.5 19 30.5C25 30.5 28.5 34 30 39.5L26 52ZM23.5 42C22 38 20 36 17.5 36C15 36 14 41 14 48C14 54 16 57.5 22 58L23.5 47ZM69 66C75 61 78 55 80 46.5L88 49.5C85 62 80 73 72 81ZM78.7 43A7 4.5 25 0 1 91.3 49A7 4.5 25 0 1 78.7 43Z",
      },
      eyes: { x: 47, y: 61, spacing: 16, scale: 1.15 },
    },
  },
  {
    id: "sprout",
    name: "Sprout",
    label: "新芽花盆",
    color: "#10b981",
    definition: {
      version: 1,
      id: "sprout",
      name: "Sprout",
      body: {
        path: "M49.5 19H50.5A3 3 0 0 1 53.5 22V46H46.5V22A3 3 0 0 1 49.5 19ZM49 38C36 41 22.5 36 17.6 23.4A1.4 1.4 0 0 1 18.4 21.6C29 17.5 41.5 21.5 49 34ZM51 30C57 14.5 72 8.5 82.6 11.8A1.4 1.4 0 0 1 83.5 13.4C80.5 27.5 66 35.5 51 34ZM24 44H76A4 4 0 0 1 80 48V54A4 4 0 0 1 76 58H24A4 4 0 0 1 20 54V48A4 4 0 0 1 24 44ZM24 56H76L71 84C70.4 87.5 68 90 64.5 90H35.5C32 90 29.6 87.5 29 84Z",
      },
      eyes: { x: 50, y: 71, spacing: 16, scale: 1.05 },
    },
  },
  {
    id: "potted-cactus",
    name: "Cactus",
    label: "沙漠仙人掌",
    color: "#10b981",
    definition: {
      version: 1,
      id: "potted-cactus",
      name: "Cactus",
      body: {
        path: "M50 12C63 12 71 21 71 36V72H29V36C29 21 37 12 50 12ZM14 28C18 28 21 31 21 35V43H31V55H16C11 55 8 52 8 47V35C8 31 11 28 14 28ZM86 22C89 22 92 25 92 29V41C92 46 89 49 84 49H69V37H79V29C79 25 82 22 86 22ZM22 66H78A4 4 0 0 1 82 70V75A4 4 0 0 1 78 79H22A4 4 0 0 1 18 75V70A4 4 0 0 1 22 66ZM25 76H75L71 86C70 89 67 91 63 91H37C33 91 30 89 29 86Z",
      },
      eyes: { x: 50, y: 44, spacing: 15, scale: 1.05 },
    },
  },
  {
    id: "teapot",
    name: "Teapot",
    label: "下午茶壶",
    color: "#ff5a36",
    definition: {
      version: 1,
      id: "teapot",
      name: "Teapot",
      body: {
        path: "M48 28C67 28 80 40 80 57C80 74 67 86 48 86C29 86 16 74 16 57C16 40 29 28 48 28ZM48 16C54 16 58 20 58 25C58 29 54 32 48 32C42 32 38 29 38 25C38 20 42 16 48 16ZM22 64C14 58 10 49 8 38C7 34 10 31 14 33C18 35 20 41 24 47ZM76 38C86 36 92 43 92 54C92 65 86 72 76 70ZM77 46V62C83 63 85 59 85 54C85 49 83 45 77 46Z",
      },
      eyes: { x: 48, y: 57, spacing: 16, scale: 1.15 },
    },
  },
  {
    id: "mug",
    name: "Mug",
    label: "热巧马克杯",
    color: "#ff5a36",
    definition: {
      version: 1,
      id: "mug",
      name: "Mug",
      body: {
        path: "M22 20H62C67 20 70 23 70 28V72C70 80 64 86 56 86H28C20 86 14 80 14 72V28C14 23 17 20 22 20ZM68 36C80 34 87 42 87 53C87 64 80 72 68 70ZM69 45L69 61C75.5 62 79 58.5 79 53C79 47.5 76 44 69 45Z",
      },
      eyes: { x: 42, y: 49, spacing: 16, scale: 1.15 },
    },
  },
  {
    id: "controller",
    name: "Controller",
    label: "游戏手柄",
    color: "#3b82f6",
    definition: {
      version: 1,
      id: "controller",
      name: "Controller",
      body: {
        path: "M28 22C38 20 44 23 50 23C56 23 62 20 72 22C84 24 90 34 91 48C92 62 91 76 82 80C75 83 69 78 66 72C63 67 58 66 50 66C42 66 37 67 34 72C31 78 25 83 18 80C9 76 8 62 9 48C10 34 16 24 28 22Z",
      },
      eyes: { x: 50, y: 42, spacing: 16, scale: 1.05 },
    },
  },
  {
    id: "palette",
    name: "Palette",
    label: "画师调色盘",
    color: "#f59e0b",
    definition: {
      version: 1,
      id: "palette",
      name: "Palette",
      body: {
        path: "M46 18C70 16 90 28 90 48C90 68 74 84 52 84C42 84 36 80 34 74C32 68 36 64 32 60C28 56 22 62 16 58C10 54 10 46 12 40C16 26 30 19 46 18ZM21 44A5 5 0 1 0 31 44A5 5 0 1 0 21 44Z",
      },
      eyes: { x: 58, y: 46, spacing: 17, scale: 1.15 },
    },
  },
  {
    id: "paint-brush",
    name: "Paint Brush",
    label: "灵感画笔",
    color: "#ec4899",
    definition: {
      version: 1,
      id: "paint-brush",
      name: "Paint Brush",
      body: {
        path: "M77.2 8.5C80.3 8.7 82.3 10.2 83.4 13.1C84 14.5 83.3 16.2 82.3 17.6L65.9 40.8L56.2 33.7L73.2 11C74.2 9.6 75.6 8.5 77.2 8.5ZM55.4 26.8L72.8 39.4C74.2 40.4 74.5 42.2 73.5 43.6L66.6 53C65.6 54.4 63.8 54.7 62.4 53.7L45.1 41C43.7 40 43.4 38.2 44.4 36.8L51.2 27.4C52.2 26 54 25.8 55.4 26.8ZM48.4 38.7L63.7 49.8C67.9 57.1 66.8 65.9 61.8 72.9C54.7 82.6 41.2 86.6 25.2 85.1C22.2 85 20 82.9 21 79.9C24.6 71.4 21.1 57.1 28.2 47.4C33.3 40.4 40.8 37.4 48.4 38.7Z",
      },
      eyes: { x: 44, y: 59, spacing: 16, scale: 1.05 },
    },
  },
  {
    id: "royal-crown",
    name: "Crown",
    label: "国王王冠",
    color: "#f59e0b",
    definition: {
      version: 1,
      id: "royal-crown",
      name: "Crown",
      body: {
        path: "M16 32L33 46L46 24C48 21 52 21 54 24L67 46L84 32C88 29 92 32 91 37L83 78C82 83 78 86 72 86H28C22 86 18 83 17 78L9 37C8 32 12 29 16 32ZM13 18A6 6 0 1 1 13 30A6 6 0 1 1 13 18ZM50 10A6.5 6.5 0 1 1 50 23A6.5 6.5 0 1 1 50 10ZM87 18A6 6 0 1 1 87 30A6 6 0 1 1 87 18Z",
      },
      eyes: { x: 50, y: 63, spacing: 18, scale: 1.15 },
    },
  },
  {
    id: "magic-key",
    name: "Key",
    label: "秘境钥匙",
    color: "#f59e0b",
    definition: {
      version: 1,
      id: "magic-key",
      name: "Key",
      body: {
        path: "M50 10C68 10 82 23 82 40C82 54 71 66 57 69V86C57 89 55 91 51 91H36C33 91 31 89 31 86V82C31 79 33 77 36 77H43V73H38C35 73 33 71 33 68V65C33 62 35 60 38 60H43V69C29 66 18 54 18 40C18 23 32 10 50 10ZM44 20A6 6 0 1 0 56 20A6 6 0 1 0 44 20Z",
      },
      eyes: { x: 50, y: 44, spacing: 16, scale: 1.1 },
    },
  },
  {
    id: "barbell",
    name: "Barbell",
    label: "力量杠铃",
    color: "#475569",
    definition: {
      version: 1,
      id: "barbell",
      name: "Barbell",
      body: {
        path: "M12 41H12A4 4 0 0 1 16 45V55A4 4 0 0 1 12 59H12A4 4 0 0 1 8 55V45A4 4 0 0 1 12 41ZM18 29H18A4 4 0 0 1 22 33V67A4 4 0 0 1 18 71H18A4 4 0 0 1 14 67V33A4 4 0 0 1 18 29ZM26 17H26A5 5 0 0 1 31 22V78A5 5 0 0 1 26 83H26A5 5 0 0 1 21 78V22A5 5 0 0 1 26 17ZM38 33H62A10 10 0 0 1 72 43V57A10 10 0 0 1 62 67H38A10 10 0 0 1 28 57V43A10 10 0 0 1 38 33ZM74 17H74A5 5 0 0 1 79 22V78A5 5 0 0 1 74 83H74A5 5 0 0 1 69 78V22A5 5 0 0 1 74 17ZM82 29H82A4 4 0 0 1 86 33V67A4 4 0 0 1 82 71H82A4 4 0 0 1 78 67V33A4 4 0 0 1 82 29ZM88 41H88A4 4 0 0 1 92 45V55A4 4 0 0 1 88 59H88A4 4 0 0 1 84 55V45A4 4 0 0 1 88 41Z",
      },
      eyes: { x: 50, y: 50, spacing: 15, scale: 1.05 },
    },
  },
  {
    id: "rocket",
    name: "Rocket",
    label: "星际火箭",
    color: "#ff5a36",
    definition: {
      version: 1,
      id: "rocket",
      name: "Rocket",
      body: {
        path: "M46 10C48 8.5 52 8.5 54 10C64 17 71 29 71 44V72H29V44C29 29 36 17 46 10ZM29 56H71C80 61 86 70 86 80C86 84 83 86 79 85L72 83H28L21 85C17 86 14 84 14 80C14 70 20 61 29 56ZM42 80H58C59 86 55 90 50 92C45 90 41 86 42 80Z",
      },
      eyes: { x: 50, y: 46, spacing: 15, scale: 1.05 },
    },
  },
  {
    id: "lightbulb",
    name: "Lightbulb",
    label: "灵感灯泡",
    color: "#f59e0b",
    definition: {
      version: 1,
      id: "lightbulb",
      name: "Lightbulb",
      body: {
        path: "M36 72V66C36 60 18 55 18 40A32 32 0 0 1 82 40C82 55 64 60 64 66V72ZM36 68H64V77A4 4 0 0 1 60 81H40A4 4 0 0 1 36 77ZM43 78H57V84A4 4 0 0 1 53 88H47A4 4 0 0 1 43 84Z",
      },
      eyes: { x: 50, y: 40, spacing: 17, scale: 1.2 },
    },
  },
  {
    id: "book",
    name: "Book",
    label: "智慧书卷",
    color: "#3b82f6",
    definition: {
      version: 1,
      id: "book",
      name: "Book",
      body: {
        path: "M12 32C12 29 14 27 17 26C30 21.5 42 23 50 31C58 23 70 21.5 83 26C86 27 88 29 88 32V64H89C90.7 64 92 65.3 92 67V75C92 77 90.5 78 88.5 77.5C76 75 60 76 50 84C40 76 24 75 11.5 77.5C9.5 78 8 77 8 75V67C8 65.3 9.3 64 11 64H12Z",
      },
      eyes: { x: 50, y: 51, spacing: 18, scale: 1.1 },
    },
  },
  {
    id: "star",
    name: "Star",
    label: "派大星",
    color: "#f59e0b",
    definition: {
      version: 1,
      id: "star",
      name: "Star",
      body: {
        path: "M53.7 17.95L62 31.2Q64.1 34.6 68 35.6L83.1 39.3Q89.9 41 85.4 46.4L75.4 58.3Q72.8 61.4 73.1 65.4L74.2 81Q74.7 88 68.2 85.4L53.7 79.5Q50 78 46.3 79.5L31.8 85.4Q25.3 88 25.8 81L26.9 65.4Q27.2 61.4 24.6 58.3L14.6 46.4Q10.1 41 16.9 39.3L32 35.6Q35.9 34.6 38 31.2L46.3 17.95Q50 12 53.7 17.95Z",
      },
      eyes: { x: 50, y: 52, spacing: 16, scale: 1.1 },
    },
  },
];

export interface ParsedBotAvatar {
  preset: BotAvatarPreset;
  color: string;
  customDef?: AvatarDefinition;
}

export function formatBotAvatarUri(
  id: string,
  color?: string,
  customDef?: AvatarDefinition
): string {
  const preset = BOT_AVATAR_PRESETS.find((p) => p.id === id);
  const effectiveColor = (color || preset?.color || "#ff5a36").replace(/^#/, "");
  if (customDef) {
    const encodedDef = encodeURIComponent(JSON.stringify(customDef));
    return `${BOT_AVATAR_URI_PREFIX}custom?color=%23${effectiveColor}&def=${encodedDef}`;
  }
  return `${BOT_AVATAR_URI_PREFIX}${id}?color=%23${effectiveColor}`;
}

export function isBotAvatarUri(avatar?: unknown): avatar is string {
  return typeof avatar === "string" && avatar.trim().startsWith(BOT_AVATAR_URI_PREFIX);
}

export function parseBotAvatarUri(uri?: string | null): ParsedBotAvatar | null {
  if (!isBotAvatarUri(uri)) return null;
  const trimmed = uri.trim().slice(BOT_AVATAR_URI_PREFIX.length);
  const [rawId, queryString = ""] = trimmed.split("?");
  const params = new URLSearchParams(queryString);
  const rawColor = params.get("color");
  let color = "#ff5a36";
  if (rawColor && /^#?[0-9a-fA-F]{3,6}$/.test(rawColor)) {
    color = rawColor.startsWith("#") ? rawColor : `#${rawColor}`;
  }

  if (rawId === "custom" && params.get("def")) {
    try {
      const def = JSON.parse(decodeURIComponent(params.get("def")!)) as AvatarDefinition;
      if (def && def.body?.path && def.eyes) {
        return {
          preset: {
            id: def.id || "custom",
            name: def.name || "Custom",
            label: def.name || "自定义",
            color,
            definition: def,
          },
          color,
          customDef: def,
        };
      }
    } catch (_) { }
  }

  const preset = BOT_AVATAR_PRESETS.find((p) => p.id === rawId);
  if (!preset) return null;
  if (!rawColor) color = preset.color;
  return { preset, color };
}
