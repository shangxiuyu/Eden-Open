import { readFile, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const APP_ENTRY = "src/client/main.tsx";
const ROUTE_ENTRIES = {
  login: "src/client/pages/LoginPage.jsx",
  chatroom: "src/client/components/layout/WeChatLayout.tsx",
};
const TIMESTAMPED_ASSET = /-\d{13}(?=\.[^.]+$)/;

function sortedUnique(values) {
  return [...new Set(values)].sort();
}

export function findManifestKey(manifest, sourcePath) {
  const directMatch = Object.entries(manifest).find(([, asset]) => asset.src === sourcePath);
  if (directMatch) return directMatch[0];

  const suffixMatch = Object.entries(manifest).find(([key, asset]) =>
    key.endsWith(sourcePath) || asset.src?.endsWith(sourcePath)
  );
  if (suffixMatch) return suffixMatch[0];

  // Vite may collapse a fully dynamic module into an output-keyed manifest
  // entry without a `src` field. Its logical chunk name remains stable.
  const chunkName = path.basename(sourcePath, path.extname(sourcePath));
  const namedDynamicMatch = Object.entries(manifest).find(([, asset]) =>
    asset.isDynamicEntry && asset.name === chunkName
  );
  return namedDynamicMatch?.[0] ?? null;
}

export function collectImportClosure(manifest, entryKeys) {
  const pending = [...entryKeys];
  const visited = new Set();

  while (pending.length > 0) {
    const key = pending.pop();
    if (!key || visited.has(key)) continue;
    const asset = manifest[key];
    if (!asset) throw new Error(`Manifest references missing asset: ${key}`);
    visited.add(key);
    pending.push(...(asset.imports ?? []));
  }

  return [...visited].sort();
}

export function assertContentAddressedAssets(manifest) {
  const timestampedFiles = Object.values(manifest)
    .flatMap((asset) => [asset.file, ...(asset.css ?? [])])
    .filter((file) => TIMESTAMPED_ASSET.test(file));

  if (timestampedFiles.length > 0) {
    throw new Error(
      `Timestamped asset names defeat cache reuse: ${sortedUnique(timestampedFiles).join(", ")}`
    );
  }
}

export function evaluateBudget(report, budget) {
  const violations = [];

  for (const [route, limit] of Object.entries(budget.routes ?? {})) {
    const actual = report.routes[route];
    if (!actual) {
      violations.push(`${route}: route is missing from the performance report`);
      continue;
    }
    if (actual.gzipBytes > limit.maxGzipBytes) {
      violations.push(
        `${route}: ${actual.gzipBytes} gzip bytes exceeds the ${limit.maxGzipBytes} byte route budget`
      );
    }
  }

  const entryAsset = Object.values(report.routes)
    .flatMap((route) => route.assets)
    .find((asset) => asset.file === report.appEntryFile);
  const entryLimit = budget.initialJavaScript;
  if (!entryAsset) {
    violations.push(`initial JavaScript asset is missing: ${report.appEntryFile}`);
  } else if (entryLimit) {
    if (entryAsset.bytes > entryLimit.maxBytes) {
      violations.push(
        `initial JavaScript: ${entryAsset.file} is ${entryAsset.bytes} bytes, above ${entryLimit.maxBytes}`
      );
    }
    if (entryAsset.gzipBytes > entryLimit.maxGzipBytes) {
      violations.push(
        `initial JavaScript: ${entryAsset.file} is ${entryAsset.gzipBytes} gzip bytes, above ${entryLimit.maxGzipBytes}`
      );
    }
  }

  return { passed: violations.length === 0, violations };
}

async function describeAsset(distDir, file) {
  const filePath = path.join(distDir, file);
  const content = await readFile(filePath);
  const details = await stat(filePath);
  return {
    file,
    bytes: details.size,
    gzipBytes: gzipSync(content).length,
  };
}

export async function createBundleReport(manifest, distDir) {
  assertContentAddressedAssets(manifest);

  const appEntry = findManifestKey(manifest, APP_ENTRY)
    ?? Object.entries(manifest).find(([, asset]) => asset.isEntry)?.[0];
  if (!appEntry) throw new Error("Could not find the frontend application entry in the Vite manifest.");

  const routes = {};
  for (const [route, sourcePath] of Object.entries(ROUTE_ENTRIES)) {
    const routeEntry = findManifestKey(manifest, sourcePath);
    if (!routeEntry) throw new Error(`Could not find ${route} route entry (${sourcePath}) in the Vite manifest.`);

    const closure = collectImportClosure(manifest, [appEntry, routeEntry]);
    const files = sortedUnique(
      closure.flatMap((key) => [manifest[key].file, ...(manifest[key].css ?? [])])
    );
    const assets = await Promise.all(files.map((file) => describeAsset(distDir, file)));
    routes[route] = {
      entries: [appEntry, routeEntry],
      manifestKeys: closure,
      assets: assets.sort((left, right) => right.bytes - left.bytes),
      bytes: assets.reduce((total, asset) => total + asset.bytes, 0),
      gzipBytes: assets.reduce((total, asset) => total + asset.gzipBytes, 0),
    };
  }

  return {
    schemaVersion: 1,
    appEntry,
    appEntryFile: manifest[appEntry].file,
    routes,
  };
}

function formatKilobytes(bytes) {
  return `${(bytes / 1024).toFixed(1)} KB`;
}

function printSummary(report) {
  console.log("Frontend route-closure report");
  for (const [route, details] of Object.entries(report.routes)) {
    console.log(
      `${route}: ${formatKilobytes(details.bytes)} raw, ${formatKilobytes(details.gzipBytes)} gzip, ${details.assets.length} assets`
    );
  }
  if (report.budget) {
    console.log(`Budget: ${report.budget.passed ? "passed" : "failed"}`);
    for (const violation of report.budget.violations) console.log(`  ${violation}`);
  }
}

async function main() {
  const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
  const distDir = path.join(frontendDir, "dist");
  const manifestPath = path.join(distDir, ".vite", "manifest.json");
  const reportPath = path.join(distDir, "performance-report.json");
  const budgetPath = path.join(frontendDir, "scripts", "performance-budget.json");
  const manifest = JSON.parse(await readFile(manifestPath, "utf8"));
  const report = await createBundleReport(manifest, distDir);
  const budget = JSON.parse(await readFile(budgetPath, "utf8"));
  report.budget = evaluateBudget(report, budget);

  await writeFile(reportPath, `${JSON.stringify(report, null, 2)}\n`);
  printSummary(report);
  console.log(`Wrote ${path.relative(frontendDir, reportPath)}`);
  if (process.argv.includes("--check") && !report.budget.passed) {
    throw new Error(`Performance budget failed:\n${report.budget.violations.join("\n")}`);
  }
}

const isExecutedDirectly = process.argv[1]
  && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (isExecutedDirectly) {
  main().catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
}
