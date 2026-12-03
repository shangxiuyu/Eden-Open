import { describe, expect, it } from "vitest";

import {
  assertContentAddressedAssets,
  collectImportClosure,
  evaluateBudget,
  findManifestKey,
} from "./performance-report.mjs";
import { assertSameManifest } from "./verify-build-determinism.mjs";

const manifest = {
  "src/client/main.jsx": {
    file: "assets/index-abcd1234.js",
    isEntry: true,
    imports: ["_shared"],
  },
  "src/client/pages/LoginPage.jsx": {
    file: "assets/LoginPage-9876abcd.js",
    imports: ["_shared"],
  },
  "src/client/components/layout/WeChatLayout.tsx": {
    file: "assets/WeChatLayout-fedc9876.js",
    imports: ["_shared"],
    css: ["assets/WeChatLayout-1234abcd.css"],
  },
  _shared: {
    file: "assets/shared-a1b2c3d4.js",
  },
};

describe("performance build tools", () => {
  it("follows static imports without pulling lazy route siblings into a route closure", () => {
    expect(collectImportClosure(manifest, ["src/client/main.jsx", "src/client/pages/LoginPage.jsx"])).toEqual([
      "_shared",
      "src/client/main.jsx",
      "src/client/pages/LoginPage.jsx",
    ]);
  });

  it("rejects timestamped asset names that disable content-addressed caching", () => {
    expect(() => assertContentAddressedAssets({
      entry: { file: "assets/index-a1b2c3d4-1785651697785.js" },
    })).toThrow("Timestamped asset names");
  });

  it("finds a fully dynamic module when Vite omits its source path", () => {
    expect(findManifestKey({
      "_WeChatLayout-a1b2c3d4.js": {
        file: "assets/WeChatLayout-a1b2c3d4.js",
        name: "WeChatLayout",
        isDynamicEntry: true,
      },
    }, "src/client/components/layout/WeChatLayout.tsx")).toBe("_WeChatLayout-a1b2c3d4.js");
  });

  it("accepts stable manifests and rejects changed build output", () => {
    expect(() => assertContentAddressedAssets(manifest)).not.toThrow();
    expect(() => assertSameManifest("{\\\"entry\\\":1}", "{\\\"entry\\\":1}")).not.toThrow();
    expect(() => assertSameManifest("{\\\"entry\\\":1}", "{\\\"entry\\\":2}")).toThrow("different Vite manifests");
  });

  it("reports route and initial asset budget violations by name", () => {
    const report = {
      appEntryFile: "assets/index-a1b2c3d4.js",
      routes: {
        login: {
          gzipBytes: 101,
          assets: [{ file: "assets/index-a1b2c3d4.js", bytes: 301, gzipBytes: 201 }],
        },
      },
    };
    const budget = {
      routes: { login: { maxGzipBytes: 100 }, chatroom: { maxGzipBytes: 100 } },
      initialJavaScript: { maxBytes: 300, maxGzipBytes: 200 },
    };

    expect(evaluateBudget(report, budget)).toEqual({
      passed: false,
      violations: [
        "login: 101 gzip bytes exceeds the 100 byte route budget",
        "chatroom: route is missing from the performance report",
        "initial JavaScript: assets/index-a1b2c3d4.js is 301 bytes, above 300",
        "initial JavaScript: assets/index-a1b2c3d4.js is 201 gzip bytes, above 200",
      ],
    });
  });
});
