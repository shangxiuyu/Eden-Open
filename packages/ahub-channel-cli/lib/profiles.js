import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { installNanobotNative } from "./writers/nanobot.js";

export async function loadProfiles(root) {
  const names = ["nanobot-native", "hermes-acp", "stdio-bridge"];
  const profiles = [];
  for (const name of names) {
    profiles.push(JSON.parse(await readFile(join(root, "profiles", `${name}.json`), "utf8")));
  }
  return profiles;
}

export async function buildInstallPlan(root, profile, env, options = {}) {
  const steps = [];
  const commands = [];
  const next = [];

  if (profile.name === "nanobot-native") {
    steps.unshift("Patch nanobot with nanobot.channels.ahub and enable channels.ahub.");
    steps.push(
      "Vendor ahub-channel-sdk into nanobot.",
      "Start an AHub channel connector with stable agent identity.",
      "Show pairing code in the agent terminal.",
      "Bind the code in AHub → Connect AI → Pairing Code.",
    );
    commands.push("python -m nanobot gateway");
    const writer = await installNanobotNative(root, env, options);
    next.push(...writer.next);
    if (!options.write) next.push("Re-run with --write after reviewing the files above.");
    return { profile, env, steps, commands, next, files: writer.files, write: Boolean(options.write) };
  } else if (profile.name === "hermes-acp") {
    steps.unshift("Run Hermes through the AHub ACP bridge profile.");
    steps.push(
      "Start an AHub channel connector with stable agent identity.",
      "Show pairing code in the agent terminal.",
      "Bind the code in AHub → Connect AI → Pairing Code.",
    );
    commands.push("hermes acp");
    next.push("For a fully native Hermes product path, add a Hermes platform plugin profile next.");
  } else {
    steps.push(
      "Install or vendor ahub-channel-sdk.",
      "Start an AHub channel connector with stable agent identity.",
      "Show pairing code in the agent terminal.",
      "Bind the code in AHub → Connect AI → Pairing Code.",
    );
    commands.push("ahub-channel install --profile stdio-bridge --command '<your-agent --headless>'");
    next.push("Upgrade to native_channel when the agent exposes a bus/channel API.");
  }

  if (options.write) {
    const outDir = join(env.cwd, ".ahub-channel");
    await mkdir(outDir, { recursive: true });
    await writeFile(
      join(outDir, "profile.json"),
      JSON.stringify({ profile: profile.name, runtime: profile.runtime }, null, 2),
    );
    steps.push("Wrote .ahub-channel/profile.json.");
  } else {
    next.push("Re-run with --write to create .ahub-channel/profile.json.");
  }

  return { profile, env, steps, commands, next, files: [], write: Boolean(options.write) };
}
