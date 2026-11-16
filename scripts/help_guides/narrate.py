#!/usr/bin/env python3
"""Narrate the maintained help scripts using the app's existing Groq TTS.

Only authored tutorial text is sent. No account/customer content is involved.
Audio is cached by text+voice hash; rerunning never bills unchanged lines.
"""
import hashlib
import json
import logging
import os
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
WORK = Path(os.environ.get('HELP_GUIDES_WORK', '/mnt/external/transcriber-help-guides-20261116'))
VOICE = 'hannah'


def main():
    from app.services.orpheus_service import synthesize
    logging.disable(logging.CRITICAL)  # Provider diagnostics are not public assets.
    WORK.mkdir(parents=True, exist_ok=True)
    catalog = json.loads((Path(__file__).parent / 'catalog.json').read_text())
    for guide in catalog:
        for step in guide['steps']:
            digest = hashlib.sha256((VOICE + step['text']).encode()).hexdigest()[:20]
            target = WORK / f'{digest}.wav'
            if not target.exists():
                target.write_bytes(synthesize(step['text'], voice=VOICE))
            with wave.open(str(target), 'rb') as audio:
                seconds = audio.getnframes() / audio.getframerate()
                assert 1 < seconds < 40, 'Unexpected narration duration'
            step.update(audio=str(target), speechSeconds=seconds)
        print(f"Narration ready: {guide['id']}", flush=True)
    (WORK / 'narrated.json').write_text(json.dumps(catalog, indent=2))


if __name__ == '__main__':
    main()
