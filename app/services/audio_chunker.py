"""Audio chunking service using ffmpeg."""
import os
import math
import subprocess
import logging
from typing import List, Dict
from pathlib import Path

logger = logging.getLogger(__name__)

CHUNK_DURATION_SEC = 750  # ~24MB at 16kHz mono 16-bit
OVERLAP_SEC = 30

def process_audio_to_chunks(input_path: str, task_id: str, output_dir: Path) -> List[Dict]:
    """Convert audio to 16kHz mono WAV and split into chunks with overlap if size > 23MB.
    
    Args:
        input_path: Path to the downloaded/uploaded file.
        task_id: Unique task identifier.
        output_dir: Directory where chunks should be saved.
        
    Returns:
        A list of dicts:
        [{'file': path, 'index': int, 'total': int, 'start_offset_sec': float}]
    """
    normalized_wav = str(output_dir / f"{task_id}_normalized.wav")
    
    logger.info(f"Normalizing audio for chunking: {input_path}")
    
    try:
        subprocess.run([
            "ffmpeg", "-y", "-i", str(input_path), 
            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", 
            normalized_wav
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as e:
        logger.error(f"Failed to normalize audio: {e.stderr.decode()}")
        raise RuntimeError("Failed to normalize audio for chunking")

    # Get exact duration using ffprobe
    res = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration", 
        "-of", "default=noprint_wrappers=1:nokey=1", normalized_wav
    ], capture_output=True, text=True, check=True)
    
    total_duration = float(res.stdout.strip())
    file_size_mb = os.path.getsize(normalized_wav) / (1024 * 1024)
    
    # If smaller than 23MB, just return it as a single chunk
    if file_size_mb <= 23:
        logger.info(f"Audio file is {file_size_mb:.2f}MB. No chunking required.")
        chunk_file = str(output_dir / f"{task_id}_chunk_1_of_1.wav")
        os.rename(normalized_wav, chunk_file)
        return [{"file": chunk_file, "index": 1, "total": 1, "start_offset_sec": 0.0}]
        
    step = CHUNK_DURATION_SEC - OVERLAP_SEC
    total_chunks = math.ceil((total_duration - OVERLAP_SEC) / step)
    if total_chunks <= 0: 
        total_chunks = 1
        
    logger.info(f"Audio file is {file_size_mb:.2f}MB. Chunking into {total_chunks} pieces.")
    chunks = []
    
    for i in range(total_chunks):
        start = i * step
        end = min(start + CHUNK_DURATION_SEC, total_duration)
        duration = end - start
        
        chunk_file = str(output_dir / f"{task_id}_chunk_{i+1}_of_{total_chunks}.wav")
        
        subprocess.run([
            "ffmpeg", "-y", "-i", normalized_wav,
            "-ss", str(start), "-t", str(duration),
            "-c", "copy", chunk_file
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        
        chunks.append({
            "file": chunk_file,
            "index": i + 1,
            "total": total_chunks,
            "start_offset_sec": float(start),
        })
        
    try:
        os.remove(normalized_wav)
    except OSError:
        pass
        
    return chunks
