import { readFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { detectEnvironment } from "./detect.js";
import { buildInstallPlan, loadProfiles } from "./profiles.js";

const __dirname = dirname(fileURLToPath(import.meta.url));
const root = resolve(__dirname, "..");

function usage() {
  return `AHub Channel CLI

Usage:
  ahub-channel list-profiles
  ahub-channel detect [--target <path>] [--json]
  ahub-channel install [--profile <name>] [--target <path>] [--write] [--force] [--json]
  ahub-channel doctor [--target <path>] [--json]
  ahub-channel status [--target <path>] [--json]

Examples:
  npx -y @ahub/channel-cli@latest install
  npx -y @ahub/channel-cli@latest install --profile nanobot-native --target /path/to/nanobot --write
`;
}

function has(args, flag) {
  return args.includes(flag);
}

function valueOf(args, flag) {
  const idx = args.indexOf(flag);
  if (idx === -1) return null;
  return args[idx + 1] || null;
}

function printJson(value) {
  console.log(JSON.stringify(value, null, 2));
}

async function loadCatalog() {
  return JSON.parse(await readFile(join(root, "catalog.json"), "utf8"));
}

function chooseProfile(profiles, env, requested) {
  if (requested) {
    const found = profiles.find((p) => p.name === requested);
    if (!found) throw new Error(`unknown profile: ${requested}`);
    return found;
  }
  const candidates = profiles
    .filter((p) => p.detect?.some((d) => env.signals[d]))
    .sort((a, b) => (b.priority || 0) - (a.priority || 0));
  return candidates[0] || profiles.find((p) => p.name === "stdio-bridge");
}

function printPlan(plan) {
  console.log(`Profile: ${plan.profile.name}`);
  console.log(`Runtime: ${plan.profile.runtime.kind} / ${plan.profile.runtime.adapter}`);
  console.log(`Target: ${plan.env.cwd}`);
  console.log("");
  console.log("Plan:");
  for (const step of plan.steps) console.log(`  - ${step}`);
  console.log("");
  if (plan.files?.length) {
    console.log(plan.write ? "Changed files:" : "Files to change:");
    for (const file of plan.files) {
      console.log(`  - ${file.path}`);
      for (const action of file.actions || []) console.log(`      ${action}`);
    }
    console.log("");
  }
  if (plan.commands.length) {
    console.log("Commands:");
    for (const cmd of plan.commands) console.log(`  ${cmd}`);
    console.log("");
  }
  console.log("Next:");
  for (const item of plan.next) console.log(`  - ${item}`);
}

export async function main(args) {
  const cmd = args[0] || "help";
  if (cmd === "help" || cmd === "--help" || cmd === "-h") {
    console.log(usage());
    return;
  }

  const json = has(args, "--json");
  const profiles = await loadProfiles(root);
  const target = resolve(valueOf(args, "--target") || process.cwd());

  if (cmd === "list-profiles") {
    const catalog = await loadCatalog();
    if (json) return printJson({ profiles, catalog });
    for (const profile of profiles) {
      console.log(`${profile.name}\t${profile.runtime.kind}/${profile.runtime.adapter}\t${profile.description}`);
    }
    return;
  }

  if (cmd === "detect") {
    const env = await detectEnvironment(target);
    if (json) return printJson(env);
    console.log("Detected signals:");
    for (const [key, value] of Object.entries(env.signals)) {
      if (value) console.log(`  - ${key}`);
    }
    if (!Object.values(env.signals).some(Boolean)) console.log("  - none");
    return;
  }

  if (cmd === "install") {
    const env = await detectEnvironment(target);
    const profile = chooseProfile(profiles, env, valueOf(args, "--profile"));
    const plan = await buildInstallPlan(root, profile, env, {
      write: has(args, "--write"),
      force: has(args, "--force"),
    });
    if (json) return printJson(plan);
    printPlan(plan);
    return;
  }

  if (cmd === "doctor" || cmd === "status") {
    const env = await detectEnvironment(target);
    const profile = chooseProfile(profiles, env, valueOf(args, "--profile"));
    const report = {
      ok: true,
      cwd: process.cwd(),
      profile: profile?.name || null,
      signals: env.signals,
      notes: [
        "AHub reachability is checked by the runtime connector during pairing.",
        "Run install --write only after reviewing the generated plan.",
      ],
    };
    if (json) return printJson(report);
    console.log(`Profile: ${report.profile}`);
    console.log(`OK: ${report.ok}`);
    for (const note of report.notes) console.log(`- ${note}`);
    return;
  }

  throw new Error(`unknown command: ${cmd}\n\n${usage()}`);
}
