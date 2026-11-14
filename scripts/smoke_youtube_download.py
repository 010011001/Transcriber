"""Fully download/convert a YouTube URL with the installed application runtime.

Run inside an API/worker container. Uses no STT/LLM, database writes or credits.
The temporary audio directory is removed after verification.
"""
import argparse
import json
import logging
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from app.config import settings
    from app.services.dependency_canary import _probe_ytdlp
    from app.services.downloader import Downloader
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('url')
    parser.add_argument('--expected-duration', type=float)
    args = parser.parse_args()
    version = _probe_ytdlp()
    if not version['ok']:
        raise RuntimeError(version.get('error', 'Downloader version check failed'))
    started = time.monotonic()
    logging.disable(logging.CRITICAL)
    parent = str(settings.UPLOAD_DIR) if settings.UPLOAD_DIR.is_dir() else None
    with tempfile.TemporaryDirectory(prefix='.youtube-smoke-', dir=parent) as directory:
        downloader = Downloader(Path(directory))
        file, _ = downloader.download_audio_from_url(args.url, task_id='smoke', title='youtube-smoke')
        probe = subprocess.run(['ffprobe', '-v', 'error', '-show_entries',
                                'format=duration:stream=codec_name,sample_rate,channels',
                                '-of', 'json', file], capture_output=True, text=True,
                               timeout=30, check=True)
        media = json.loads(probe.stdout)
        stream = media['streams'][0]
        duration = float(media['format']['duration'])
        assert stream['codec_name'] == 'pcm_s16le'
        assert stream['sample_rate'] == '16000' and stream['channels'] == 1
        assert duration > 0
        if args.expected_duration is not None:
            assert abs(duration - args.expected_duration) < 2, 'Unexpected decoded duration'
        result = {'passed': True, 'yt_dlp': version['detail'],
                  'seconds': round(time.monotonic() - started, 2),
                  'decoded_audio_seconds': duration, 'wav_bytes': Path(file).stat().st_size,
                  'codec': stream['codec_name'], 'sample_rate': 16000, 'channels': 1}
    result['temporary_files_removed'] = True
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        error = re.sub(r'https?://\S+', '[URL]', str(exc))
        print(json.dumps({'passed': False, 'error_type': type(exc).__name__, 'error': error[-1000:]}),
              file=sys.stderr, flush=True)
        raise SystemExit(1)
