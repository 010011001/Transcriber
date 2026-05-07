import json
import re

transcript = '[{"start": 0.0, "end": 2.0, "text": "Idol, nandito si Raymart."}]'

try:
    segments = json.loads(transcript)
    if isinstance(segments, list) and len(segments) > 0 and "text" in segments[0]:
        text_to_translate = ""
        for idx, seg in enumerate(segments):
            text_to_translate += f"[{idx}] {seg.get('text', '')}\n"
        
        # simulated LLM output
        llm_out = "[0] Idol, Raymart is here."
        
        for line in llm_out.split('\n'):
            match = re.match(r'^\[(\d+)\]\s*(.*)', line.strip())
            if match:
                idx = int(match.group(1))
                if 0 <= idx < len(segments):
                    segments[idx]['text'] = match.group(2).strip()
                    
        print(json.dumps(segments))
except Exception as e:
    print("Error:", e)
