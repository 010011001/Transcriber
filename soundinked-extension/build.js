#!/usr/bin/env node
// =============================================================================
// soundinked-extension / build.js
// =============================================================================
// Zero-dependency build script. Run with `node build.js`.
//
// Produces:
//   dist/chromium/  — Chrome / Edge / Brave / Opera (MV3) loadable unpacked
//                      extension. Uses manifests/manifest.v3.json renamed to
//                      manifest.json. The browser_action "key" is `action`.
//   dist/firefox/    — Firefox (MV2) loadable temporary / permanent add-on.
//                      Uses manifests/manifest.v2.json renamed to manifest.json.
//
// This is a pure file copy. No bundler, no transpiler. Source is already
// hand-written modern JS that all evergreen browsers understand. We keep
// panel.css in the source tree (for review / future chrome.runtime.getURL()
// usage); content.js inlines the same styles into a Shadow DOM root, so the
// dist package needs no extra wiring.
// =============================================================================

const fs = require("fs");
const path = require("path");

const ROOT = __dirname;
const SRC_DIR = path.join(ROOT, "src");
const MANIFESTS_DIR = path.join(ROOT, "manifests");
const DIST_DIR = path.join(ROOT, "dist");

// Targets: name -> { sourceManifest, outDir }
const TARGETS = [
  {
    name: "chromium",
    sourceManifest: path.join(MANIFESTS_DIR, "manifest.v3.json"),
    outDir: path.join(DIST_DIR, "chromium"),
  },
  {
    name: "firefox",
    sourceManifest: path.join(MANIFESTS_DIR, "manifest.v2.json"),
    outDir: path.join(DIST_DIR, "firefox"),
  },
];

// -----------------------------------------------------------------------------
// Helpers
// -----------------------------------------------------------------------------
function ensureDir(p) {
  fs.mkdirSync(p, { recursive: true });
}

function copyDirRecursive(src, dst) {
  ensureDir(dst);
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    const s = path.join(src, entry.name);
    const d = path.join(dst, entry.name);
    if (entry.isDirectory()) {
      copyDirRecursive(s, d);
    } else if (entry.isFile()) {
      fs.copyFileSync(s, d);
    }
  }
}

function rmDir(p) {
  if (fs.existsSync(p)) {
    fs.rmSync(p, { recursive: true, force: true });
  }
}

// -----------------------------------------------------------------------------
// Build steps
// -----------------------------------------------------------------------------
function buildTarget(target) {
  console.log(`\n→ Building ${target.name} → ${path.relative(ROOT, target.outDir)}`);

  // Clean and recreate.
  rmDir(target.outDir);
  ensureDir(target.outDir);

  // Copy src/ → outDir/src/.
  copyDirRecursive(SRC_DIR, path.join(target.outDir, "src"));

  // Validate the source manifest before we copy it.
  const manifestRaw = fs.readFileSync(target.sourceManifest, "utf8");
  let manifestJson;
  try {
    manifestJson = JSON.parse(manifestRaw);
  } catch (err) {
    throw new Error(
      `Invalid JSON in ${path.relative(ROOT, target.sourceManifest)}: ${err.message}`
    );
  }
  if (!manifestJson.manifest_version) {
    throw new Error(
      `Missing manifest_version in ${path.relative(ROOT, target.sourceManifest)}`
    );
  }

  // Write manifest.json (renamed from manifest.vN.json).
  fs.writeFileSync(
    path.join(target.outDir, "manifest.json"),
    JSON.stringify(manifestJson, null, 2) + "\n"
  );

  // Sanity check: every file referenced by the manifest must exist in outDir.
  const referenced = [];
  function collect(p) {
    if (typeof p === "string") referenced.push(p);
    else if (Array.isArray(p)) p.forEach(collect);
    else if (p && typeof p === "object") Object.values(p).forEach(collect);
  }
  // Glob patterns (e.g. "src/icons/*.png") are intentionally NOT collected
  // for existence checks — they reference many files and Chrome validates
  // them itself. We still want to verify directory prefixes exist.
  // icons / action icons / background service_worker / scripts
  collect(manifestJson.icons);
  if (manifestJson.action) collect(manifestJson.action.default_icon);
  if (manifestJson.browser_action) collect(manifestJson.browser_action.default_icon);
  if (manifestJson.background) {
    collect(manifestJson.background.service_worker);
    collect(manifestJson.background.scripts);
  }
  if (Array.isArray(manifestJson.content_scripts)) {
    for (const cs of manifestJson.content_scripts) collect(cs.js);
  }
  if (Array.isArray(manifestJson.web_accessible_resources)) {
    for (const w of manifestJson.web_accessible_resources) {
      if (typeof w === "string") {
        if (!w.includes("*")) referenced.push(w);
      } else if (w && Array.isArray(w.resources)) {
        for (const r of w.resources) {
          if (typeof r === "string" && !r.includes("*")) referenced.push(r);
        }
      }
    }
  }
  const missing = [];
  for (const ref of referenced) {
    const abs = path.join(target.outDir, ref);
    if (!fs.existsSync(abs)) missing.push(ref);
  }
  if (missing.length) {
    throw new Error(
      `Missing files referenced by manifest in ${target.name}: ${missing.join(", ")}`
    );
  }

  console.log(
    `  ✓ manifest_version=${manifestJson.manifest_version}, ` +
    `${referenced.length} referenced files, all present.`
  );
}

(function main() {
  try {
    ensureDir(DIST_DIR);
    let failed = false;
    for (const t of TARGETS) {
      try {
        buildTarget(t);
      } catch (err) {
        console.error(`  ✗ ${t.name} build failed: ${err.message}`);
        failed = true;
      }
    }
    if (failed) process.exit(1);
    console.log("\nBuild complete.");
    console.log("Load in Chrome:  chrome://extensions → enable Developer mode → " +
                "'Load unpacked' → dist/chromium");
    console.log("Load in Firefox: about:debugging#/runtime/this-firefox → " +
                "'Load Temporary Add-on…' → dist/firefox/manifest.json");
  } catch (err) {
    console.error("Build failed:", err);
    process.exit(1);
  }
})();
