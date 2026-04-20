import os
import time
import subprocess
from pathlib import Path
from app.services.audio_chunker import process_audio_to_chunks

def make_dummy_file(filename, size_mb):
    path = f"/app/uploads/{filename}"
    # create random noise using ffmpeg for valid audio
    duration = int(size_mb * (1024 * 1024) / 32000)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"anoisesrc=r=16000:a=0.1", "-t", str(duration), "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", path], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return path

try:
    print("Generating 22MB dummy file...")
    path1 = make_dummy_file("test_22mb.wav", 22)
    start1 = time.time()
    res1 = process_audio_to_chunks(path1, "task_22", Path("/app/uploads"))
    dur1 = time.time() - start1
    print("File of 22MB -> num chunks:", len(res1), "sizes:", [round(os.path.getsize(c["file"])/1024/1024, 2) for c in res1], "time:", round(dur1, 2))

    print("Generating 26MB dummy file...")
    path2 = make_dummy_file("test_26mb.wav", 26)
    start2 = time.time()
    res2 = process_audio_to_chunks(path2, "task_26", Path("/app/uploads"))
    dur2 = time.time() - start2
    print("File of 26MB -> num chunks:", len(res2), "sizes:", [round(os.path.getsize(c["file"])/1024/1024, 2) for c in res2], "time:", round(dur2, 2))
    
    print("Generating 100MB dummy file...")
    path3 = make_dummy_file("test_100mb.wav", 100)
    start3 = time.time()
    res3 = process_audio_to_chunks(path3, "task_100", Path("/app/uploads"))
    dur3 = time.time() - start3
    print("File of 100MB -> num chunks:", len(res3), "sizes:", [round(os.path.getsize(c["file"])/1024/1024, 2) for c in res3], "time:", round(dur3, 2))

except Exception as e:
    print("Error:", e)
