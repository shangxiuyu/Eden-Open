'use strict';

/**
 * Local "Site Learnings" registry for Eden Web AI Capture & Shadow Agents.
 *
 * Inspired by ego-browser's `learnings/<site>/` layout: stores declarative
 * extraction rules (`manifest.json`) and readable structure notes (`notes.md`)
 * per hostname so learned adapters persist cleanly across restarts and offline
 * launches without modifying main.js.
 */

const fs = require('fs');
const path = require('path');

function normalizeHost(rawHost) {
  return String(rawHost || '')
    .trim()
    .toLowerCase()
    .replace(/^https?:\/\//, '')
    .replace(/\/.*$/, '')
    .replace(/:\d+$/, '')
    .replace(/^www\./, '');
}

function safeHostDirName(host) {
  return normalizeHost(host).replace(/[^a-z0-9._-]+/g, '_').slice(0, 100);
}

function formatLearningNotes(host, manifest, skeleton) {
  const lines = [
    `# ${host}`,
    '',
    `- Updated: ${manifest.updatedAt}`,
    `- Confidence: ${manifest.confidence || 'unknown'}`,
    `- Source: ${manifest.source || 'llm'}`,
    '',
    '## Message Selectors',
    ...(manifest.selectors || []).map((s) => `- \`${s}\``),
    '',
    '## Role Hints',
    `- userHints: ${JSON.stringify(manifest.userHints || [])}`,
    `- assistantHints: ${JSON.stringify(manifest.assistantHints || [])}`,
  ];
  if (skeleton && Array.isArray(skeleton.testids) && skeleton.testids.length) {
    lines.push('', '## Observed data-testid Counts');
    for (const item of skeleton.testids.slice(0, 15)) {
      if (Array.isArray(item)) lines.push(`- \`${item[0]}\`: ${item[1]}`);
    }
  }
  return lines.join('\n') + '\n';
}

function createSiteLearningsStore(options = {}) {
  const dirs = [];
  if (options.userDir) dirs.push(path.resolve(options.userDir));
  if (options.builtinDir) dirs.push(path.resolve(options.builtinDir));

  function hostCandidates(host) {
    const clean = normalizeHost(host);
    if (!clean) return [];
    const list = [clean];
    const parts = clean.split('.');
    if (parts.length > 2) {
      list.push(parts.slice(-2).join('.'));
    }
    return list;
  }

  function loadForHost(host) {
    const candidates = hostCandidates(host);
    for (const dir of dirs) {
      for (const h of candidates) {
        const safe = safeHostDirName(h);
        if (!safe) continue;
        const manifestPath = path.join(dir, safe, 'manifest.json');
        try {
          if (!fs.existsSync(manifestPath)) continue;
          const parsed = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
          if (parsed && Array.isArray(parsed.selectors) && parsed.selectors.length > 0) {
            return {
              ok: true,
              cached: true,
              localCache: true,
              host: h,
              selectors: parsed.selectors,
              userHints: Array.isArray(parsed.userHints) ? parsed.userHints : [],
              assistantHints: Array.isArray(parsed.assistantHints) ? parsed.assistantHints : [],
              confidence: parsed.confidence || 'medium',
            };
          }
        } catch (_) {}
      }
    }
    return null;
  }

  function saveForHost(host, rule, skeleton) {
    const userDir = options.userDir ? path.resolve(options.userDir) : null;
    if (!userDir) return null;
    const clean = normalizeHost(host);
    const safe = safeHostDirName(clean);
    if (!safe || !rule || !Array.isArray(rule.selectors) || !rule.selectors.length) return null;

    const targetDir = path.join(userDir, safe);
    const manifest = {
      id: safe,
      host: clean,
      selectors: rule.selectors.map((s) => String(s || '').trim()).filter(Boolean),
      userHints: Array.isArray(rule.userHints) ? rule.userHints.map(String).filter(Boolean) : [],
      assistantHints: Array.isArray(rule.assistantHints) ? rule.assistantHints.map(String).filter(Boolean) : [],
      confidence: String(rule.confidence || 'medium'),
      source: String(rule.source || 'llm'),
      updatedAt: new Date().toISOString(),
    };
    if (!manifest.selectors.length) return null;

    fs.mkdirSync(targetDir, { recursive: true });
    fs.writeFileSync(path.join(targetDir, 'manifest.json'), JSON.stringify(manifest, null, 2), 'utf8');
    fs.writeFileSync(path.join(targetDir, 'notes.md'), formatLearningNotes(clean, manifest, skeleton), 'utf8');
    return manifest;
  }

  function listLearnings() {
    const seen = new Set();
    const out = [];
    for (const dir of dirs) {
      try {
        if (!fs.existsSync(dir)) continue;
        for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
          if (!entry.isDirectory()) continue;
          const manifestPath = path.join(dir, entry.name, 'manifest.json');
          if (!fs.existsSync(manifestPath)) continue;
          const parsed = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
          const host = parsed && parsed.host ? parsed.host : entry.name;
          if (seen.has(host)) continue;
          seen.add(host);
          out.push({
            host,
            selectors: parsed.selectors || [],
            confidence: parsed.confidence || 'unknown',
            updatedAt: parsed.updatedAt || null,
          });
        }
      } catch (_) {}
    }
    return out;
  }

  return { loadForHost, saveForHost, listLearnings };
}

module.exports = {
  normalizeHost,
  safeHostDirName,
  formatLearningNotes,
  createSiteLearningsStore,
};

