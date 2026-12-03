import { execFile } from "node:child_process";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

export function assertSameManifest(firstManifest, secondManifest) {
  if (firstManifest !== secondManifest) {
    throw new Error("Two builds from the same source produced different Vite manifests.");
  }
}

async function build(frontendDir) {
  const viteBin = path.join(frontendDir, "node_modules", "vite", "bin", "vite.js");
  await execFileAsync(process.execPath, [viteBin, "build"], {
    cwd: frontendDir,
    maxBuffer: 10 * 1024 * 1024,
  });
}

async function main() {
  const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
  const manifestPath = path.join(frontendDir, "dist", ".vite", "manifest.json");

  await build(frontendDir);
  const firstManifest = await readFile(manifestPath, "utf8");
  await build(frontendDir);
  const secondManifest = await readFile(manifestPath, "utf8");
  assertSameManifest(firstManifest, secondManifest);
  console.log("Build determinism check passed.");
}

const isExecutedDirectly = process.argv[1]
  && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (isExecutedDirectly) {
  main().catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
}
