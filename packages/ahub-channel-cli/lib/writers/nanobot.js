import { access, mkdir, readFile, writeFile } from "node:fs/promises";
import { join, relative } from "node:path";

async function exists(path) {
  try {
    await access(path);
    return true;
  } catch {
    return false;
  }
}

async function readUtf8(path) {
  return readFile(path, "utf8");
}

function rel(root, path) {
  return relative(root, path) || ".";
}

function insertBefore(text, needle, insert) {
  const idx = text.indexOf(needle);
  if (idx === -1) {
    throw new Error(`could not find patch anchor: ${needle.trim()}`);
  }
  return `${text.slice(0, idx)}${insert}${text.slice(idx)}`;
}

function patchSchema(text) {
  const actions = [];
  let next = text;

  if (!next.includes("class AHubConfig(Base):")) {
    const configClass = `\n\nclass AHubConfig(Base):\n    \"\"\"AHub native channel configuration.\"\"\"\n\n    enabled: bool = False\n    name: str = \"nanobot\"\n    agent_id: str = \"nanobot-fixed-id\"\n    server_url: str = \"ws://127.0.0.1:8000/ws/agent/connect\"\n    room_id: str = \"default\"\n    token: str = \"\"\n    allow_from: list[str] = Field(default_factory=list)\n    history_mode: str = \"turn\"  # \"turn\" = current AHub turn only, \"room\"/\"ahub\" = nanobot room memory, \"agent\" = native room id\n    show_progress: bool = False\n    show_reasoning: bool = False\n`;
    next = insertBefore(next, "\n\nclass ChannelsConfig(Base):", configClass);
    actions.push("insert AHubConfig");
  }

  if (!next.includes("ahub: AHubConfig = Field(default_factory=AHubConfig)")) {
    const anchor = "    qq: QQConfig = Field(default_factory=QQConfig)\n";
    next = insertBefore(next, anchor, "    ahub: AHubConfig = Field(default_factory=AHubConfig)\n");
    actions.push("add channels.ahub config");
  }

  return { text: next, actions };
}

function patchManager(text) {
  if (text.includes("self.config.channels.ahub.enabled")) {
    return { text, actions: [] };
  }

  const block = `

        # AHub channel
        if self.config.channels.ahub.enabled:
            try:
                from nanobot.channels.ahub import AHubChannelAdapter
                self.channels["ahub"] = AHubChannelAdapter(
                    self.config.channels.ahub,
                    self.bus,
                )
                logger.info("AHub channel enabled")
            except ImportError as e:
                logger.warning("AHub channel not available: {}", e)
`;
  const anchor = `        # QQ channel
        if self.config.channels.qq.enabled:`;
  return {
    text: insertBefore(text, anchor, block),
    actions: ["register AHubChannelAdapter"],
  };
}

export async function installNanobotNative(root, env, options = {}) {
  const target = env.cwd;
  const paths = {
    manager: join(target, "nanobot", "channels", "manager.py"),
    schema: join(target, "nanobot", "config", "schema.py"),
    adapter: join(target, "nanobot", "channels", "ahub.py"),
    sdk: join(target, "nanobot", "channels", "ahub_channel.py"),
    profile: join(target, ".ahub-channel", "profile.json"),
  };

  if (!(await exists(paths.manager)) || !(await exists(paths.schema))) {
    throw new Error(`target does not look like a nanobot source tree: ${target}`);
  }

  const files = [];
  const adapterExists = await exists(paths.adapter);
  const sdkExists = await exists(paths.sdk);
  if (options.write && (adapterExists || sdkExists) && !options.force) {
    throw new Error("nanobot AHub adapter already exists; pass --force to overwrite generated adapter/sdk");
  }

  const [adapterTemplate, sdkText, managerText, schemaText] = await Promise.all([
    readUtf8(join(root, "templates", "nanobot", "ahub.py")),
    readUtf8(join(root, "templates", "python", "ahub_channel.py")),
    readUtf8(paths.manager),
    readUtf8(paths.schema),
  ]);

  const managerPatch = patchManager(managerText);
  const schemaPatch = patchSchema(schemaText);
  const profile = {
    profile: "nanobot-native",
    runtime: {
      kind: "nanobot",
      adapter: "native_channel",
    },
    channel: "ahub",
    contextPolicy: {
      historyOwner: "ahub",
      inboundContext: "current_turn",
      durableOutboundOnly: true,
      progressVisible: false,
      reasoningVisible: false,
    },
  };

  files.push({
    path: rel(target, paths.adapter),
    actions: [
      adapterExists && !options.force
        ? "exists; pass --force with --write to overwrite"
        : adapterExists
          ? "overwrite native AHub channel adapter"
          : "create native AHub channel adapter",
    ],
  });
  files.push({
    path: rel(target, paths.sdk),
    actions: [
      sdkExists && !options.force
        ? "exists; pass --force with --write to overwrite"
        : sdkExists
          ? "overwrite vendored ahub_channel SDK"
          : "vendor standalone ahub_channel SDK",
    ],
  });
  files.push({
    path: rel(target, paths.schema),
    actions: schemaPatch.actions.length ? schemaPatch.actions : ["already configured"],
  });
  files.push({
    path: rel(target, paths.manager),
    actions: managerPatch.actions.length ? managerPatch.actions : ["already registered"],
  });
  files.push({
    path: rel(target, paths.profile),
    actions: ["write install metadata"],
  });

  if (options.write) {
    await mkdir(join(target, "nanobot", "channels"), { recursive: true });
    await mkdir(join(target, ".ahub-channel"), { recursive: true });
    await writeFile(paths.adapter, adapterTemplate);
    await writeFile(paths.sdk, sdkText);
    if (managerPatch.actions.length) await writeFile(paths.manager, managerPatch.text);
    if (schemaPatch.actions.length) await writeFile(paths.schema, schemaPatch.text);
    await writeFile(paths.profile, `${JSON.stringify(profile, null, 2)}\n`);
  }

  return {
    files,
    next: [
      "Enable channels.ahub.enabled in nanobot config and set serverUrl/token if needed.",
      "Keep channels.ahub.historyMode as turn unless you deliberately want nanobot to keep its own room memory in addition to AHub.",
      "Start nanobot; AHub will print a pairing code in the agent terminal.",
    ],
  };
}
