export type HarnessPreset = "standard" | "code" | "minimal" | "cordis";
export type HarnessPluginCategory =
  | "core"
  | "interface"
  | "memory"
  | "tools"
  | "workflow"
  | "runtime"
  | "integrations"
  | "governance";
export type HarnessArtifactKind =
  | "preset"
  | "dsh-package"
  | "eden-adapter"
  | "eden-roadmap";

export interface HarnessPluginSource {
  kind: "dsh-monorepo" | "eden-local" | "eden-roadmap";
  repository: string | null;
  directory: string | null;
  packageName?: string;
  version: string;
  entrypoints: {
    host: boolean;
    client: boolean;
  };
}

export type HarnessUiSlot =
  | "session.sidebar"
  | "session.toolbar"
  | "message.card"
  | "workspace.panel"
  | "conversation.surface";

export interface HarnessUiContribution {
  pluginId: string;
  slot: HarnessUiSlot;
  kind: "harness-workspace" | "harness-conversation" | "status-list" | "tool-activity";
  title: string;
}

export interface HarnessPlugin {
  id: string;
  version: string;
  name: string;
  description: string;
  category: HarnessPluginCategory;
  tags: string[];
  trust: string;
  availability: "available" | "unavailable";
  availabilityNote: string;
  protected: boolean;
  artifactKind: HarnessArtifactKind;
  installMode: "composition" | "protected" | "none";
  source: HarnessPluginSource;
  sourceNote: string;
  effects: { preset?: HarnessPreset };
  uiContributions: HarnessUiContribution[];
}

export interface HarnessManifest {
  schemaVersion: number;
  protectedCore: string[];
  plugins: string[];
  resolvedPreset: HarnessPreset;
  uiContributions: HarnessUiContribution[];
}

export interface HarnessProfile {
  id: string;
  name: string;
  isDefault: boolean;
  currentRevision: number;
  createdAt: string | null;
  updatedAt: string | null;
  revision: {
    id: string;
    revision: number;
    sourceRevision: number | null;
    manifest: HarnessManifest;
    createdAt: string | null;
  };
}

export interface HarnessCommunitySource {
  id: string;
  name: string;
  description: string;
  kind: "json" | "markdown";
  catalogUrl: string;
  homepageUrl: string;
  warning: string;
  candidateCount: number;
  updatedAt: string | null;
  readOnly: true;
}

export interface HarnessCommunityCandidate {
  id: string;
  sourceId: string;
  externalId: string;
  name: string;
  description: string;
  repositoryUrl: string;
  candidate: Record<string, unknown>;
  reviewStatus: "pending" | "approved" | "rejected";
  reviewedBy: string | null;
  reviewedAt: string | null;
  createdAt: string | null;
  updatedAt: string | null;
  installable: false;
}

export interface HarnessCommunityCandidatePage {
  candidates: HarnessCommunityCandidate[];
  total: number;
  limit: number;
  offset: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isPreset(value: unknown): value is HarnessPreset {
  return value === "standard" || value === "code" || value === "minimal" || value === "cordis";
}

function isPluginCategory(value: unknown): value is HarnessPluginCategory {
  return value === "core" ||
    value === "interface" ||
    value === "memory" ||
    value === "tools" ||
    value === "workflow" ||
    value === "runtime" ||
    value === "integrations" ||
    value === "governance";
}

function asString(value: unknown, field: string): string {
  if (typeof value !== "string") throw new Error(`Harness API returned an invalid ${field}`);
  return value;
}

function asOptionalString(value: unknown, field: string): string | null {
  if (value === null || value === undefined) return null;
  return asString(value, field);
}

function asNumber(value: unknown, field: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`Harness API returned an invalid ${field}`);
  }
  return value;
}

function parseContribution(value: unknown): HarnessUiContribution {
  if (!isRecord(value)) throw new Error("Harness API returned an invalid UI contribution");
  const slot = asString(value.slot, "UI slot");
  if (
    slot !== "session.sidebar" &&
    slot !== "session.toolbar" &&
    slot !== "message.card" &&
    slot !== "workspace.panel" &&
    slot !== "conversation.surface"
  ) {
    throw new Error("Harness API returned an unsupported UI slot");
  }
  const kind = asString(value.kind, "UI contribution kind");
  if (
    kind !== "harness-workspace" &&
    kind !== "harness-conversation" &&
    kind !== "status-list" &&
    kind !== "tool-activity"
  ) {
    throw new Error("Harness API returned an unsupported UI contribution kind");
  }
  return {
    pluginId: asString(value.pluginId, "plugin ID"),
    slot,
    kind,
    title: asString(value.title, "UI contribution title"),
  };
}

function parsePlugin(value: unknown): HarnessPlugin {
  if (
    !isRecord(value) ||
    !isRecord(value.effects) ||
    !isRecord(value.source) ||
    !Array.isArray(value.uiContributions)
  ) {
    throw new Error("Harness API returned an invalid plugin");
  }
  const availability = asString(value.availability, "plugin availability");
  if (availability !== "available" && availability !== "unavailable") {
    throw new Error("Harness API returned an invalid plugin availability");
  }
  const preset = value.effects.preset;
  if (preset !== undefined && !isPreset(preset)) {
    throw new Error("Harness API returned an invalid plugin preset");
  }
  if (typeof value.protected !== "boolean") {
    throw new Error("Harness API returned an invalid protected flag");
  }
  const category = asString(value.category, "plugin category");
  if (!isPluginCategory(category)) {
    throw new Error("Harness API returned an unsupported plugin category");
  }
  if (!Array.isArray(value.tags)) {
    throw new Error("Harness API returned invalid plugin tags");
  }
  const artifactKind = asString(value.artifactKind, "plugin artifact kind");
  if (
    artifactKind !== "preset" &&
    artifactKind !== "dsh-package" &&
    artifactKind !== "eden-adapter" &&
    artifactKind !== "eden-roadmap"
  ) {
    throw new Error("Harness API returned an unsupported plugin artifact kind");
  }
  const installMode = asString(value.installMode, "plugin install mode");
  if (installMode !== "composition" && installMode !== "protected" && installMode !== "none") {
    throw new Error("Harness API returned an unsupported plugin install mode");
  }
  const entrypoints = value.source.entrypoints;
  if (!isRecord(entrypoints) || typeof entrypoints.host !== "boolean" || typeof entrypoints.client !== "boolean") {
    throw new Error("Harness API returned invalid plugin entrypoints");
  }
  return {
    id: asString(value.id, "plugin ID"),
    version: asString(value.version, "plugin version"),
    name: asString(value.name, "plugin name"),
    description: asString(value.description, "plugin description"),
    category,
    tags: value.tags.map((tag) => asString(tag, "plugin tag")),
    trust: asString(value.trust, "plugin trust"),
    availability,
    availabilityNote: asString(value.availabilityNote, "plugin availability note"),
    protected: value.protected,
    artifactKind,
    installMode,
    source: {
      kind: (() => {
        const kind = asString(value.source.kind, "plugin source kind");
        if (kind !== "dsh-monorepo" && kind !== "eden-local" && kind !== "eden-roadmap") {
          throw new Error("Harness API returned an unsupported plugin source kind");
        }
        return kind;
      })(),
      repository: value.source.repository === null ? null : asString(value.source.repository, "plugin repository"),
      directory: value.source.directory === null ? null : asString(value.source.directory, "plugin directory"),
      ...(value.source.packageName === undefined
        ? {}
        : { packageName: asString(value.source.packageName, "plugin package name") }),
      version: asString(value.source.version, "plugin source version"),
      entrypoints: { host: entrypoints.host, client: entrypoints.client },
    },
    sourceNote: asString(value.sourceNote, "plugin source note"),
    effects: preset ? { preset } : {},
    uiContributions: value.uiContributions.map(parseContribution),
  };
}

function parseManifest(value: unknown): HarnessManifest {
  if (!isRecord(value) || !Array.isArray(value.protectedCore) || !Array.isArray(value.plugins) || !Array.isArray(value.uiContributions)) {
    throw new Error("Harness API returned an invalid profile manifest");
  }
  const resolvedPreset = value.resolvedPreset;
  if (!isPreset(resolvedPreset)) throw new Error("Harness API returned an invalid resolved preset");
  return {
    schemaVersion: asNumber(value.schemaVersion, "manifest schema version"),
    protectedCore: value.protectedCore.map((item) => asString(item, "protected plugin ID")),
    plugins: value.plugins.map((item) => asString(item, "plugin ID")),
    resolvedPreset,
    uiContributions: value.uiContributions.map(parseContribution),
  };
}

function parseProfile(value: unknown): HarnessProfile {
  if (!isRecord(value) || !isRecord(value.revision)) {
    throw new Error("Harness API returned an invalid profile");
  }
  if (typeof value.isDefault !== "boolean") {
    throw new Error("Harness API returned an invalid default profile flag");
  }
  const sourceRevision = value.revision.sourceRevision;
  if (sourceRevision !== null && sourceRevision !== undefined && typeof sourceRevision !== "number") {
    throw new Error("Harness API returned an invalid source revision");
  }
  return {
    id: asString(value.id, "profile ID"),
    name: asString(value.name, "profile name"),
    isDefault: value.isDefault,
    currentRevision: asNumber(value.currentRevision, "current revision"),
    createdAt: asOptionalString(value.createdAt, "profile created time"),
    updatedAt: asOptionalString(value.updatedAt, "profile updated time"),
    revision: {
      id: asString(value.revision.id, "revision ID"),
      revision: asNumber(value.revision.revision, "revision"),
      sourceRevision: sourceRevision === undefined ? null : sourceRevision,
      manifest: parseManifest(value.revision.manifest),
      createdAt: asOptionalString(value.revision.createdAt, "revision created time"),
    },
  };
}

function parseCommunitySource(value: unknown): HarnessCommunitySource {
  if (!isRecord(value) || typeof value.readOnly !== "boolean" || value.readOnly !== true) {
    throw new Error("Harness API returned an invalid community source");
  }
  const kind = asString(value.kind, "community source kind");
  if (kind !== "json" && kind !== "markdown") {
    throw new Error("Harness API returned an unsupported community source kind");
  }
  return {
    id: asString(value.id, "community source ID"),
    name: asString(value.name, "community source name"),
    description: asString(value.description, "community source description"),
    kind,
    catalogUrl: asString(value.catalogUrl, "community source catalog URL"),
    homepageUrl: asString(value.homepageUrl, "community source homepage URL"),
    warning: asString(value.warning, "community source warning"),
    candidateCount: asNumber(value.candidateCount, "community candidate count"),
    updatedAt: asOptionalString(value.updatedAt, "community source update time"),
    readOnly: true,
  };
}

function parseCommunityCandidate(value: unknown): HarnessCommunityCandidate {
  if (!isRecord(value) || !isRecord(value.candidate)) {
    throw new Error("Harness API returned an invalid community candidate");
  }
  const reviewStatus = asString(value.reviewStatus, "community candidate review status");
  if (reviewStatus !== "pending" && reviewStatus !== "approved" && reviewStatus !== "rejected") {
    throw new Error("Harness API returned an invalid community candidate review status");
  }
  if (typeof value.installable !== "boolean" || value.installable !== false) {
    throw new Error("Harness API returned an invalid community candidate installation state");
  }
  return {
    id: asString(value.id, "community candidate ID"),
    sourceId: asString(value.sourceId, "community candidate source ID"),
    externalId: asString(value.externalId, "community candidate external ID"),
    name: asString(value.name, "community candidate name"),
    description: asString(value.description, "community candidate description"),
    repositoryUrl: asString(value.repositoryUrl, "community candidate repository URL"),
    candidate: value.candidate,
    reviewStatus,
    reviewedBy: asOptionalString(value.reviewedBy, "community candidate reviewer"),
    reviewedAt: asOptionalString(value.reviewedAt, "community candidate review time"),
    createdAt: asOptionalString(value.createdAt, "community candidate creation time"),
    updatedAt: asOptionalString(value.updatedAt, "community candidate update time"),
    installable: false,
  };
}

async function request(path: string, init?: RequestInit): Promise<Record<string, unknown>> {
  const response = await fetch(path, init);
  const body: unknown = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = isRecord(body) && typeof body.detail === "string" ? body.detail : "Harness 请求失败";
    throw new Error(detail);
  }
  if (!isRecord(body)) throw new Error("Harness API returned an invalid response");
  return body;
}

export const harnessProfilesAPI = {
  async listPlugins(): Promise<HarnessPlugin[]> {
    const body = await request("/api/harness/plugins");
    if (!Array.isArray(body.plugins)) throw new Error("Harness API returned an invalid plugin list");
    return body.plugins.map(parsePlugin);
  },

  async listProfiles(): Promise<HarnessProfile[]> {
    const body = await request("/api/harness/profiles");
    if (!Array.isArray(body.profiles)) throw new Error("Harness API returned an invalid profile list");
    return body.profiles.map(parseProfile);
  },

  async createRevision(profileId: string, pluginIds: string[]): Promise<HarnessProfile> {
    const body = await request(`/api/harness/profiles/${encodeURIComponent(profileId)}/revisions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pluginIds }),
    });
    return parseProfile(body.profile);
  },

  async setDefault(profileId: string): Promise<HarnessProfile> {
    const body = await request(`/api/harness/profiles/${encodeURIComponent(profileId)}/default`, {
      method: "PATCH",
    });
    return parseProfile(body.profile);
  },

  async listCommunitySources(): Promise<HarnessCommunitySource[]> {
    const body = await request("/api/harness/community-sources");
    if (!Array.isArray(body.sources)) throw new Error("Harness API returned an invalid community source list");
    return body.sources.map(parseCommunitySource);
  },

  async listCommunityCandidates(): Promise<HarnessCommunityCandidatePage> {
    const body = await request("/api/harness/community-candidates");
    if (!Array.isArray(body.candidates)) throw new Error("Harness API returned an invalid community candidate list");
    return {
      candidates: body.candidates.map(parseCommunityCandidate),
      total: asNumber(body.total, "community candidate total"),
      limit: asNumber(body.limit, "community candidate limit"),
      offset: asNumber(body.offset, "community candidate offset"),
    };
  },

  async refreshCommunitySource(sourceId: string): Promise<HarnessCommunitySource> {
    const body = await request(
      `/api/harness/community-sources/${encodeURIComponent(sourceId)}/refresh`,
      { method: "POST" },
    );
    return parseCommunitySource(body.source);
  },

  async getWebUiStatus(): Promise<{ running: boolean; port: number; url: string }> {
    return request("/api/harness/webui/status");
  },

  async startWebUi(): Promise<{ ok: boolean; url: string; error?: string }> {
    return request("/api/harness/webui/start", { method: "POST" });
  },

  async stopWebUi(): Promise<{ ok: boolean }> {
    return request("/api/harness/webui/stop", { method: "POST" });
  },
};
