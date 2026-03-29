# Redesign Notes

## Overview
This document records design decisions, approximations, and deviations made during the Neon Architect UI redesign.

---

## Fonts

### Decision: Space Grotesk + Manrope + JetBrains Mono
- **Display/Headlines:** Space Grotesk (wght 300-900)
- **Body/Labels:** Manrope (wght 200-800)
- **Code/Mono:** JetBrains Mono (wght 400-700)

### Why:
- Space Grotesk provides the "High-Tech" editorial voice per DESIGN.md
- Manrope offers exceptional legibility at small sizes for body text
- JetBrains Mono for technical labels and status indicators

### Note:
The original Stitch HTML used `Space Grotesk` + `Manrope` only. We added `JetBrains Mono` for monospace elements (speaker labels, code-like text) to add visual hierarchy. This is an enhancement not present in the original Stitch.

---

## Animation Decisions

### Infinity Loop Animation (Screen 2)
The original Stitch HTML used an external image asset (`infinity symbol made of woven energy strands`). We **approximated** this with CSS-only animation:

- 3 concentric pulsing rings (CSS `@keyframes infinity-pulse`)
- Core glow effect (`@keyframes infinity-glow`)
- 2 orbiting particles (`@keyframes infinity-orbit`)

**Why approximation:** No access to the original image asset, and CSS-only approach is lighter weight.

### Progress Bar
Original Stitch used `width: 68%` hardcoded. Our implementation:
- Dynamic width driven by JavaScript polling (`updateProcessingScreen()`)
- Gradient fill from `primary-dim` → `primary` → `secondary`
- White shimmer overlay for "active thinking" glow effect

### Shimmer Loading Effect
Used `@keyframes shimmer` with opacity animation on placeholder lines. Original Stitch had static skeleton blocks - we animated them.

---

## API Endpoint Assumptions

### Existing Endpoints (confirmed working):
- `POST /transcribe/file` - File upload
- `POST /transcribe/url` - URL transcription
- `GET /status/{task_id}` - Poll status
- `POST /transcribe/process` - Process transcript actions

### Assumed Endpoints (not in original backend):
- `GET /api/dashboard-stats` - Dashboard statistics
  - Expected response: `{ pending, processing, completed, failed }`
- `GET /api/workers` - Worker health list
  - Expected response: `[{ name, load, status }]`

**Note:** These endpoints may need to be implemented in the backend or the Dashboard screen will show placeholder data.

### Missing Endpoint:
- `POST /cancel/{task_id}` - Cancel an in-progress task
  - **Workaround:** Client-side polling stop + return to workspace (no server cancel call)

---

## Component Approximations

### Collaborator Avatars (Screen 1)
Original Stitch used `+12` badge with stacked circular avatars. We simplified to a single `+12` badge to avoid external image dependencies.

### External Images
All external avatar/profile images from the original Stitch HTML have been replaced:
- Sidebar user avatar: Uses Material Symbols `person` icon
- No external image dependencies

### File Type Icons
Used Material Symbols icons throughout:
- `description` - document files
- `audio_file` - audio files
- `smart_display` - video files
- `link` - URL imports

### Engine Status Indicator
Original Stitch had a progress bar with `width: 0%` showing idle state. We kept this pattern with a gradient-filled bar that animates during processing.

---

## Status Color Mapping

Per DESIGN.md and Stitch HTML:

| Status     | Color     | Hex       | Usage                    |
|------------|-----------|-----------|--------------------------|
| Processing | Amber     | #ffb13a   | Active transcription     |
| Completed  | Green     | #10b981   | Done status              |
| Failed     | Red       | #ff6e84   | Error states             |
| Pending    | Grey      | #aaaab7   | Queued items             |

**Note:** Used CSS custom properties for all status colors to ensure consistency.

---

## Screen Transitions

Single-page app architecture:
- All 3 screens exist as `<div>` elements with CSS class toggling
- `screen-workspace` (Screen 1) is default visible
- `screen-processing` (Screen 2) shows during transcription
- `screen-dashboard` (Screen 3) shows for Analytics/Dashboard

No page reloads. JavaScript `switchScreen()` function handles visibility.

---

## Missing Stitch Components

### Not Implemented:
1. **Drag & Drop visual feedback** - Original had specific drag-over states. Basic hover states implemented instead.
2. **Video URL "Fetch Media Asset" loading state** - Shows spinner in button but no loading overlay.
3. **Tabs "Transcription" / "Analytics" sub-navigation** - Links present but navigation not implemented (would require more API endpoints).

---

## Responsive Breakpoints

| Breakpoint | Layout Changes                              |
|------------|---------------------------------------------|
| 1200px     | Bento cards full-width, stats 2x2 grid      |
| 900px      | Sidebar hidden, single column, no search   |
| 600px      | Full mobile, stacked buttons, simplified UI|

---

## Browser Compatibility

CSS features used that may need fallbacks:
- `backdrop-filter: blur()` - Modern browsers (Safari < 16 needs `-webkit-`)
- CSS Custom Properties - All modern browsers
- CSS Grid - All modern browsers
- `border-radius: 9999px` - Full rounded pills

---

## Build Output

All files output to `static/`:
- `index.html` - Complete single-page app with all 3 screens
- `styles.css` - Full CSS with design tokens and all component styles
- `app.js` - JavaScript with screen switching, upload handling, polling, dashboard
- `REDESIGN_NOTES.md` - This documentation
