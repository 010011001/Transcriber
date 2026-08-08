"""Speak the customer's lines, so a browser can play them into a fake mic.

A real voice call cannot be driven by a keyboard: the widget captures a
MediaStream and the words have to be actual audio for AssemblyAI to hear
anything. So the customer's side of the conversation is synthesized here and
handed to the browser as WAV.

A fixed vocabulary rather than one long recording, because the assistant does
not reply the same way twice — the test reads each reply and plays whichever
of these lines a person would say next.
"""
import base64
import json
import sys

from app.services.orpheus_service import synthesize

LINES = {
    "opener": ("Hello, I would like to book a dental check up on Friday the twenty "
               "first of August at three in the afternoon. My name is Reymark Fallorina."),
    "when": "Friday the twenty first of August at three in the afternoon, please.",
    "name": "My name is Reymark Fallorina.",
    "service": "A dental check up, please.",
    "notes": "No notes, thank you.",
    "yes": "Yes, please book it.",
    "no": "No thank you, that is all.",
    "repeat": "Sorry, could you say that again?",
}

out = {}
for key, text in LINES.items():
    try:
        wav = synthesize(text)
        out[key] = {"text": text, "wav_b64": base64.b64encode(wav).decode()}
        print(f"  {key:8s} {len(wav):>8,} bytes  {text[:52]}", file=sys.stderr)
    except Exception as e:
        print(f"  {key:8s} FAILED: {e}", file=sys.stderr)

with open("/tmp/customer_audio.json", "w") as f:
    json.dump(out, f)
print(f"wrote {len(out)}/{len(LINES)} lines", file=sys.stderr)
