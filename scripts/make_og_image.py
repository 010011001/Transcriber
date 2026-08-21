#!/usr/bin/env python3
"""Render the social link-preview card at frontend/public/og-image.png.

⚠️  NOT THE CURRENT CARD. Since 2026-08-21 that path holds a designed asset
    whose source is scripts/og-personas.html. Running this script OVERWRITES
    it with the generated waveform card. Only run it if you intend that, and
    bump ?v= in frontend/index.html afterwards either way.

Run this after changing the headline, the palette, or the mark:

    python3 scripts/make_og_image.py

Then bump the ?v= on the og:image and twitter:image tags in
frontend/index.html, because X, Facebook, LinkedIn and Cloudflare all cache
the image by URL. Without a new URL the old picture can survive for days.

WHY A BROWSER. The card carries real type, and there is no font rasteriser in
the Python environment here. Chrome already has one, plus the whole layout
engine, so the card is written as HTML and screenshotted. Playwright produces
a byte-identical file, so plain Chrome is used to keep this runnable without
node installed.

THE BOTTOM 120px IS DELIBERATELY EMPTY. X paints its own title pill across the
lower-left of every card, starting around 87% of the height, and it covers
whatever is underneath. Content closes at y=510 so nothing important lands
under it. Facebook and LinkedIn print the title below the image instead, where
that same gap just reads as bottom margin. If you add a row, measure where the
ink actually ends rather than assuming.

The domain is deliberately absent: every platform prints it beneath the card
already.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "frontend" / "public" / "og-image.png"
W, H = 1200, 630

# The waveform, and its collapse into the transcript's baseline. Heights follow
# a fixed pattern rather than randomness so the card is reproducible byte for
# byte — a regenerated card that differs invisibly is a confusing diff.
PATTERN = [22, 46, 30, 58, 26, 68, 38, 52, 30, 74, 34, 44, 62, 28]
DECAY = 8   # bars over which sound flattens into a line
FLOOR = 4   # the height it collapses to; matches the rule's thickness


def waveform() -> str:
    bars = [(h, 0.80 if i % 3 else 0.95) for i, h in enumerate(PATTERN)]
    for j in range(DECAY):
        t = (j + 1) / DECAY
        h = PATTERN[(len(PATTERN) + j) % len(PATTERN)]
        bars.append((round(h + (FLOOR - h) * t), 0.80 - 0.42 * t))
    return "\n      ".join(
        f'<i style="height:{h}px;opacity:{o:.2f}"></i>' for h, o in bars
    )


# The brand mark, minus the rounded-square container it wears as a favicon —
# on a field this dark the container would only draw a box around itself.
MARK = """<svg class="mark" viewBox="0 0 192 192" fill="none">
      <rect x="29.6" y="60.7" width="19" height="27.8" rx="9.5" fill="#9B8FE8" opacity=".7"/>
      <rect x="143.5" y="60.7" width="19" height="27.8" rx="9.5" fill="#9B8FE8" opacity=".7"/>
      <rect x="58" y="43" width="19" height="63.3" rx="9.5" fill="#9B8FE8" opacity=".85"/>
      <rect x="115" y="43" width="19" height="63.3" rx="9.5" fill="#9B8FE8" opacity=".85"/>
      <rect x="86.5" y="24" width="19" height="101.2" rx="9.5" fill="#fff"/>
      <rect x="93.5" y="125.2" width="5.1" height="19" fill="#fff"/>
      <circle cx="96" cy="156.1" r="11.9" fill="#fff"/>
    </svg>"""


def card_html() -> str:
    return f"""<!doctype html><meta charset="utf-8">
<style>
  * {{ margin:0; padding:0; box-sizing:border-box }}
  html, body {{ width:{W}px; height:{H}px }}
  body {{
    background:linear-gradient(160deg,#1E1349 0%,#1A1040 46%,#140C32 100%);
    font-family:'Lato',sans-serif; color:#fff; padding:48px 72px 0;
    -webkit-font-smoothing:antialiased;
  }}
  .brand {{ display:flex; align-items:center; gap:15px }}
  .mark  {{ width:48px; height:48px; display:block }}
  .word  {{ font-size:29px; font-weight:700; letter-spacing:-.015em }}

  h1 {{ margin-top:32px; font-size:76px; font-weight:900;
        line-height:1.03; letter-spacing:-.035em }}
  h1 .out {{ color:#9B8FE8 }}

  p  {{ margin-top:20px; max-width:620px; font-size:28px; font-weight:300;
        line-height:1.4; color:#C9C2F0 }}

  /* The signature: sound flattening into the line its own words sit on.
     The headline says it in English; this says it in picture. */
  .strip {{ margin-top:56px; display:flex; align-items:center; gap:16px; height:70px }}
  .bars  {{ display:flex; align-items:center; gap:7px }}
  .bars i {{ width:7px; border-radius:4px; background:#9B8FE8; display:block }}
  .line  {{ position:relative; flex:1; height:70px }}
  .rule  {{ position:absolute; left:0; right:0; top:50%; height:4px;
            transform:translateY(-50%); border-radius:2px;
            background:linear-gradient(90deg,rgba(155,143,232,.38),rgba(155,143,232,.10)) }}
  .quote {{ position:absolute; left:0; bottom:calc(50% + 15px);
            font-size:27px; color:#EFECFC; white-space:nowrap }}
  .tc    {{ font-family:'Ubuntu Sans Mono',monospace; font-size:24px;
            color:#9B8FE8; margin-right:16px; letter-spacing:.02em }}
</style>
<div class="brand">{MARK}<div class="word">SoundInked</div></div>

<h1>Audio in.<br><span class="out">Searchable text out.</span></h1>
<p>Upload a file, paste a link, or transcribe live &mdash; then translate,
   summarise, or ask questions.</p>

<div class="strip">
  <div class="bars">
      {waveform()}
  </div>
  <div class="line">
    <div class="quote"><span class="tc">00:14</span>&ldquo;so let&rsquo;s push the launch to Friday&rdquo;</div>
    <div class="rule"></div>
  </div>
</div>
"""


def find_chrome() -> str:
    for name in ("google-chrome", "chromium", "chromium-browser", "google-chrome-stable"):
        path = shutil.which(name)
        if path:
            return path
    sys.exit("No Chrome or Chromium on PATH — needed to rasterise the card's type.")


def main() -> None:
    chrome = find_chrome()
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "card.html"
        page.write_text(card_html(), encoding="utf-8")
        shot = Path(tmp) / "og-image.png"
        subprocess.run(
            [chrome, "--headless", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
             f"--screenshot={shot}", f"--window-size={W},{H}", f"file://{page}"],
            check=True, capture_output=True,
        )
        if not shot.exists():
            sys.exit("Chrome ran but wrote no screenshot.")
        OUT.write_bytes(shot.read_bytes())

    kb = OUT.stat().st_size / 1024
    print(f"wrote {OUT.relative_to(ROOT)}  {W}x{H}  {kb:.0f} KB")
    print("remember to bump ?v= on og:image and twitter:image in frontend/index.html")


if __name__ == "__main__":
    main()
