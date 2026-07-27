#!/usr/bin/env python3
"""Render the "Website assistant" help guide (MP4 + poster).

    python scripts/guide_website_assistant/render.py

Pipeline, matching how the existing guides in frontend/public/guides were made:

    narration  Orpheus (the product's own TTS) -> one WAV per scene
    frames     Playwright Chromium screenshots of storyboard.html
    mux        ffmpeg.wasm via Node (there is no system ffmpeg here)

Scene DURATIONS are derived from the narration audio, not guessed — a hardcoded
timing drifts out of sync the moment a line is reworded, and desynced narration
is the most obvious possible flaw in a help video.

Everything lands in frontend/public/guides so the Vite build copies it to
static/ like the other guides.
"""
import json
import os
import struct
import subprocess
import sys
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

OUT_DIR = REPO / "frontend" / "public" / "guides"
WORK = HERE / "build"
FPS = 25
NAME = "website-assistant"

# One entry per storyboard scene. `pad` is the beat of silence held after the
# line finishes, so a scene does not cut the instant the voice stops.
SCENES = [
    (1, "Your assistant can live on your own website, not just inside SoundInked.", 0.7),
    (2, "First, teach it about your business. A voice profile holds what it knows — "
        "your hours, your prices, and the things it must never say.", 0.6),
    (3, "Then paste one line into your site, and add your web address to the allowed "
        "list. That's the whole setup.", 0.7),
    (4, "Now your visitors can ask it anything, and it answers from what you wrote — "
        "without them signing in to anything.", 0.6),
    (5, "Switch on voice, and they can simply talk to it instead of typing. "
        "If voice is ever busy, the chat box keeps working.", 0.7),
    (6, "Connect Cal dot com or your own workflow, and it will check whether a time is "
        "really free before it offers it — then book it.", 0.7),
    (7, "Find it under Integration, website assistant.", 1.0),
]


def _wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def synth_narration() -> list:
    """One WAV per scene. Returns [(scene, wav_path, seconds)]."""
    from app.services.orpheus_service import synthesize

    WORK.mkdir(parents=True, exist_ok=True)
    out = []
    for scene, line, pad in SCENES:
        wav = WORK / f"vo{scene}.wav"
        if not wav.exists():
            print(f"  narrating scene {scene}…")
            wav.write_bytes(synthesize(line))
        seconds = _wav_seconds(wav) + pad
        out.append((scene, wav, seconds))
        print(f"    scene {scene}: {seconds:.2f}s")
    return out


def concat_wavs(parts: list, dest: Path) -> None:
    """Join the scene WAVs, padding each with its trailing silence.

    Done with the stdlib rather than ffmpeg so the audio timeline is built from
    exactly the same numbers the frame loop uses — any drift between the two
    would show up as the voice running ahead of the picture.
    """
    with wave.open(str(parts[0][1]), "rb") as first:
        params = first.getparams()

    with wave.open(str(dest), "wb") as out:
        out.setparams(params)
        for scene, wav, seconds in parts:
            with wave.open(str(wav), "rb") as w:
                out.writeframes(w.readframes(w.getnframes()))
                spoken = w.getnframes() / float(w.getframerate())
            silence = int((seconds - spoken) * params.framerate)
            if silence > 0:
                out.writeframes(b"\x00" * silence * params.sampwidth * params.nchannels)


def hand_off_to_node(timings: list) -> int:
    """Frames + mux run in Node: Playwright and ffmpeg.wasm both live in
    frontend/node_modules, and there is no system ffmpeg on this machine."""
    payload = [{"scene": scene, "seconds": round(seconds, 3)} for scene, _w, seconds in timings]
    (WORK / "timings.json").write_text(json.dumps(payload, indent=2))
    result = subprocess.run(
        ["node", str(HERE / "render.mjs")],
        cwd=str(REPO / "frontend"),
    )
    return result.returncode


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("1. Narration")
    timings = synth_narration()
    total = sum(t[2] for t in timings)
    print(f"   total {total:.1f}s")

    print("2. Audio timeline")
    concat_wavs(timings, WORK / "narration.wav")

    print("3. Frames + mux (Node)")
    if hand_off_to_node(timings) != 0:
        print("\nFAILED: the Node render step errored")
        return 1

    mp4 = OUT_DIR / f"{NAME}.mp4"
    if mp4.exists():
        mins, secs = divmod(int(total), 60)
        print(f"\nDone: {mp4} ({mp4.stat().st_size // 1024} KB, ~{mins}:{secs:02d})")
        return 0
    print("\nFAILED: no mp4 produced")
    return 1


if __name__ == "__main__":
    sys.exit(main())
