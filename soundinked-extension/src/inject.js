// =============================================================================
// soundinked-extension / src / inject.js
// =============================================================================
// Tiny script that runs in the MAIN world (the page's JS context) at
// document_start. Its only job is to set the detection flag so the
// SoundInked web app can discover the extension synchronously.
//
// This MUST be a separate content_scripts entry with "world": "MAIN"
// because the main content.js needs the ISOLATED world to access
// chrome.runtime APIs. Scripts in the MAIN world cannot call any
// chrome.* extension APIs.
// =============================================================================

try {
  window.__soundinkedExtension = true;
} catch (_e) {
  // Frozen window in some CSP contexts — the flag simply won't be set;
  // the web app will fall back to showing the install banner.
}
