"""Downloader service for video/audio URLs using yt-dlp."""
import json
import logging
import os
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

from app.services.exceptions import NetworkError

logger = logging.getLogger(__name__)

# Caption languages we accept, in preference order. Matched as a prefix so
# "en", "en-US", "en-GB" all count as English.
_CAPTION_LANGS = ("en",)


class Downloader:
    """Service for downloading audio from video URLs using yt-dlp."""

    def __init__(self, output_dir: Path):
        """Initialize the downloader.

        Args:
            output_dir: Directory to save downloaded audio files.
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        # Metadata captured by the last fetch_manual_captions() probe (yt-dlp -J).
        # Reused by download_audio_from_url on a caption MISS so we don't run a
        # second yt-dlp extraction just to get the title.
        self.last_probed_title: Optional[str] = None
        self.last_probed_duration: Optional[float] = None

    @staticmethod
    def _cookies_args() -> list:
        """Return ['--cookies', path] if a valid cookies file is configured.

        YouTube blocks datacenter IPs (e.g. AWS) with bot-detection. Supplying
        cookies exported from a logged-in browser makes yt-dlp authenticate as a
        real user and bypasses most of those challenges. Set YTDLP_COOKIES_FILE
        to the path of a Netscape-format cookies.txt. If unset or missing, we
        return [] so behavior is unchanged (no cookies = current behavior).
        """
        cookies_path = os.getenv("YTDLP_COOKIES_FILE", "").strip()
        if cookies_path and os.path.isfile(cookies_path):
            return ["--cookies", cookies_path]
        return []

    @staticmethod
    def _proxy_args() -> list:
        """Return ['--proxy', url] if a proxy is configured.

        YouTube serves media fragments with HTTP 403 to datacenter IPs (AWS/GCP),
        even when cookies + JS-challenge succeed. Routing yt-dlp through a
        residential proxy makes YouTube see a residential IP and serve media
        normally. Set YTDLP_PROXY to e.g. http://user:pass@host:port. If unset,
        returns [] (no proxy = current behavior).
        """
        proxy = os.getenv("YTDLP_PROXY", "").strip()
        if proxy:
            return ["--proxy", proxy]
        return []

    @staticmethod
    def _player_client_args() -> list:
        """Return ['--extractor-args', 'youtube:player_client=...'].

        WHY THIS IS PINNED. Left to pick for itself, yt-dlp lands on a client
        whose media URLs require a GVS PO Token, and googlevideo answers the
        media fetch with HTTP 403 without one — through the residential proxy,
        with unexpired cookies, and with the JS challenge solved. Every one of
        the usual suspects looks healthy while every YouTube download fails.

        WHY web_embedded SPECIFICALLY, and not just "a client that works".
        Avoiding the 403 is only half the job. Most clients expose NO audio-only
        formats at all, so `worstaudio/bestaudio/best` falls through to `best`
        and drags down combined video — measured at 20-52 MB for a short clip
        against 2.5 MB for the audio track. Everything here crosses the owner's
        home connection, and a long podcast as combined video would run into the
        500 MB cap. Measured on 2026-08-19, one video, audio-only formats
        offered: web 0, web_safari 0, android 0, ios 0, mweb 0, tv_embedded 4
        (which then 403s), web_embedded 72. Only web_embedded gives both.

        Verified on four videos: all selected an audio-only format (vcodec none)
        at 120 KB - 7.8 MB. web_safari trails as a fallback for videos with
        embedding disabled, where web_embedded cannot work; it costs nothing on
        the normal path because the audio-only track always wins `worstaudio`.

        Do NOT add `mweb`, `tv_embedded` or `default`. yt-dlp merges formats
        across every client listed and will select format 139 from a PO-Token
        one, 403ing exactly as before. A longer list is not a safer list — it
        was measurably worse, twice.

        YouTube retires clients regularly, so YTDLP_PLAYER_CLIENTS retunes this
        on the box without a redeploy; empty restores yt-dlp's own selection.
        """
        clients = os.getenv("YTDLP_PLAYER_CLIENTS", "web_embedded,web_safari").strip()
        if clients:
            return ["--extractor-args", f"youtube:player_client={clients}"]
        return []

    @staticmethod
    def _pick_manual_caption_lang(subtitles: dict) -> Optional[str]:
        """Return the best MANUAL caption language code available, or None.

        `subtitles` is yt-dlp's manual-subtitles map (NOT automatic_captions).
        We prefer an exact/prefix match on _CAPTION_LANGS (English). Manual
        captions are human-authored → higher quality than ASR auto-captions,
        which we deliberately ignore here.
        """
        if not isinstance(subtitles, dict) or not subtitles:
            return None
        available = list(subtitles.keys())
        # Exact match first (e.g. "en"), then prefix (e.g. "en-US", "en-GB").
        for want in _CAPTION_LANGS:
            if want in available:
                return want
        for want in _CAPTION_LANGS:
            for have in available:
                if have.lower().startswith(want.lower()):
                    return have
        return None

    @staticmethod
    def _captions_look_unpunctuated(segments: List[dict]) -> bool:
        """True when caption text has essentially no sentence punctuation.

        Some 'manual' tracks are auto-style (lowercase, no . ! ?). They render
        as a single wall of text (the transcript paragraph splitter keys off
        sentence marks), so callers skip them and transcribe with Whisper
        instead. Very short caption sets are kept (too little text to judge).
        """
        full_text = " ".join(s.get("text", "") for s in segments)
        words = full_text.split()
        if len(words) < 40:
            return False
        terminators = sum(full_text.count(ch) for ch in (".", "!", "?"))
        return terminators / len(words) < 0.01

    def fetch_manual_captions(self, url: str, task_id: str = None) -> Optional[Tuple[str, str, float]]:
        """Fetch HUMAN-authored captions for a video, if any exist.

        Returns (transcript_json, title, duration_seconds) when manual captions
        are present, or None otherwise (caller falls through to audio download).
        `transcript_json` matches the pipeline contract: a JSON string of
        [{"start": float, "end": float, "text": str}, ...] (same shape produced
        by stitch_transcripts), so it flows through save/summary unchanged.

        Auto-generated (ASR) captions are intentionally NOT used — only the
        `subtitles` map (manual) is consulted, never `automatic_captions`.

        This never raises into the happy path: any failure returns None.
        """
        import hashlib
        if task_id is None:
            task_id = hashlib.sha256(url.encode()).hexdigest()[:16]

        # ── 1. Probe metadata: is there a MANUAL caption track? ──
        try:
            probe_cmd = [
                "yt-dlp",
                "--js-runtimes", "deno:/usr/local/bin/deno",
                "--remote-components", "ejs:github",
                *self._cookies_args(),
                *self._proxy_args(),
                *self._player_client_args(),  # pin the YouTube client; the default 403s
                "-J",              # dump single-video JSON, no download
                "--no-warnings",
                "--no-playlist",
                "--no-color",
                url,
            ]
            probe = subprocess.run(
                probe_cmd, capture_output=True, text=True, check=True, timeout=90
            )
            info = json.loads(probe.stdout)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired,
                json.JSONDecodeError, FileNotFoundError) as e:
            logger.info(f"[captions] probe failed for {url}, falling back to download: {e}")
            return None

        # Stash metadata from this probe so the download path (caption MISS) can
        # reuse the title without a second yt-dlp extraction.
        title = info.get("title") or "video"
        duration_seconds = float(info.get("duration") or 0.0)
        self.last_probed_title = title
        self.last_probed_duration = duration_seconds

        lang = self._pick_manual_caption_lang(info.get("subtitles") or {})
        if not lang:
            logger.info(f"[captions] no manual captions for {url} — will download+transcribe")
            return None

        # ── 2. Download the manual caption track in json3 (has precise timing) ──
        sub_output = str(self.output_dir / f"temp_subs_{task_id}")
        fetch_cmd = [
            "yt-dlp",
            "--js-runtimes", "deno:/usr/local/bin/deno",
            "--remote-components", "ejs:github",
            *self._cookies_args(),
            *self._proxy_args(),
            *self._player_client_args(),  # pin the YouTube client; the default 403s
            "--write-subs",          # MANUAL subs only (NOT --write-auto-subs)
            "--sub-langs", lang,
            "--sub-format", "json3/vtt",
            "--skip-download",       # captions only, no media
            "--output", sub_output,
            "--no-playlist",
            "--no-color",
            "--no-warnings",
            url,
        ]
        try:
            subprocess.run(fetch_cmd, capture_output=True, text=True, check=True, timeout=120)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as e:
            logger.info(f"[captions] fetch failed for {url}, falling back to download: {e}")
            self._cleanup_caption_files(task_id)
            return None

        # yt-dlp names the file <output>.<lang>.<ext>
        sub_files = sorted(self.output_dir.glob(f"temp_subs_{task_id}*.json3")) or \
                    sorted(self.output_dir.glob(f"temp_subs_{task_id}*.vtt"))
        if not sub_files:
            logger.info(f"[captions] no caption file produced for {url} — falling back")
            self._cleanup_caption_files(task_id)
            return None

        sub_path = sub_files[0]
        try:
            raw = sub_path.read_text(encoding="utf-8", errors="replace")
            if sub_path.suffix == ".json3":
                segments = self._parse_json3_captions(raw)
            else:
                segments = self._parse_vtt_captions(raw)
        finally:
            self._cleanup_caption_files(task_id)

        if not segments:
            logger.info(f"[captions] parsed 0 segments for {url} — falling back")
            return None

        # Quality gate: some "manual" tracks are actually unpunctuated,
        # auto-style captions (lowercase, no . ! ?). They render as one giant
        # paragraph and read worse than Whisper — skip so the caller falls
        # through to audio download + punctuated transcription.
        if self._captions_look_unpunctuated(segments):
            logger.info(
                f"[captions] manual '{lang}' captions for {url} look unpunctuated "
                f"— skipping, will transcribe with Whisper instead"
            )
            return None

        logger.info(f"[captions] using {len(segments)} manual '{lang}' caption segments for {url}")
        return json.dumps(segments), title, duration_seconds

    @staticmethod
    def _parse_json3_captions(raw: str) -> List[dict]:
        """Parse YouTube json3 caption format → [{start,end,text}] segments.

        json3 events: {"tStartMs": int, "dDurationMs": int, "segs": [{"utf8": str}]}
        """
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return []
        segments: List[dict] = []
        for ev in data.get("events", []):
            segs = ev.get("segs")
            if not segs:
                continue
            text = "".join(s.get("utf8", "") for s in segs).strip()
            if not text:
                continue
            start = float(ev.get("tStartMs", 0)) / 1000.0
            dur = float(ev.get("dDurationMs", 0)) / 1000.0
            segments.append({"start": round(start, 3),
                             "end": round(start + dur, 3),
                             "text": text})
        return segments

    @staticmethod
    def _parse_vtt_captions(raw: str) -> List[dict]:
        """Parse WebVTT captions → [{start,end,text}] segments (fallback format).

        Handles the common `HH:MM:SS.mmm --> HH:MM:SS.mmm` cue lines and dedupes
        the rolling-duplicate lines YouTube VTT often emits.
        """
        import re
        ts = re.compile(
            r"(\d{2}):(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[.,](\d{3})"
        )

        def _to_sec(h, m, s, ms):
            return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

        segments: List[dict] = []
        last_text = None
        lines = raw.splitlines()
        i = 0
        while i < len(lines):
            m = ts.search(lines[i])
            if not m:
                i += 1
                continue
            start = _to_sec(*m.group(1, 2, 3, 4))
            end = _to_sec(*m.group(5, 6, 7, 8))
            i += 1
            cue_lines = []
            while i < len(lines) and lines[i].strip() and not ts.search(lines[i]):
                # strip inline tags like <00:00:01.000> and <c> styling
                clean = re.sub(r"<[^>]+>", "", lines[i]).strip()
                if clean:
                    cue_lines.append(clean)
                i += 1
            text = " ".join(cue_lines).strip()
            if text and text != last_text:
                segments.append({"start": round(start, 3),
                                 "end": round(end, 3),
                                 "text": text})
                last_text = text
        return segments

    def _cleanup_caption_files(self, task_id: str) -> None:
        """Remove temp caption files left by a caption fetch."""
        for f in self.output_dir.glob(f"temp_subs_{task_id}*"):
            try:
                f.unlink()
            except OSError:
                pass

    def download_audio_from_url(self, url: str, task_id: str = None,
                                title: Optional[str] = None) -> Tuple[str, str]:
        """Download audio from URL and extract as WAV file.

        Args:
            url: URL of the video to download.
            task_id: Unique task identifier for unique temp file paths. Falls back to
                a hash of the URL if not provided.
            title: Pre-fetched video title (e.g. from the caption probe's -J dump).
                When provided we skip the extra _get_video_title yt-dlp call —
                every yt-dlp invocation re-runs YouTube's slow JS-challenge/player
                extraction (~15s), so reusing an already-known title saves a round.

        Returns:
            Tuple of (saved_file_path, video_title).

        Raises:
            NetworkError: If download fails.
        """
        import hashlib
        logger.info(f"Downloading audio from URL: {url}")

        # Unique temp output path per task to avoid collisions between workers
        if task_id is None:
            task_id = hashlib.sha256(url.encode()).hexdigest()[:16]
        temp_output = str(self.output_dir / f"temp_audio_{task_id}")

        # Reuse a pre-fetched title if we have one (saves a redundant yt-dlp
        # extraction); otherwise fetch it now.
        if not title:
            title = self._get_video_title(url, task_id)

        # Sanitize title for filename
        safe_title = self._sanitize_filename(title)
        output_path = self.output_dir / f"{safe_title}.wav"

        # Prefer the SMALLEST audio-only stream — Whisper only needs 16kHz mono,
        # so a low-bitrate audio track transcribes identically to "bestaudio" but
        # downloads several times faster (critical over the home residential
        # proxy). Fallbacks widen the selection if a tiny track isn't available.
        # _convert_to_wav downsamples to 16kHz mono regardless.
        cmd = [
            "yt-dlp",
            "--js-runtimes", "deno:/usr/local/bin/deno",
            "--remote-components", "ejs:github",
            *self._cookies_args(),  # bypass YouTube bot-detection on datacenter IPs
            *self._proxy_args(),  # route via residential proxy to avoid 403 on media
            *self._player_client_args(),  # pin the YouTube client; the default 403s
            "--format", "worstaudio/bestaudio/best",
            "--max-filesize", "500M",  # cap download size to prevent disk-fill DoS
            "--output", temp_output,
            "--no-playlist",
            "--no-color",
            url
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                timeout=600  # 10 minute timeout for download
            )
            logger.info(f"yt-dlp output: {result.stdout}")

            # Find the downloaded file (yt-dlp may have added extension)
            # Retry logic for race condition where file exists but isn't fully written
            temp_files = None
            for attempt in range(4):
                exact_match = Path(temp_output)
                if exact_match.exists():
                    temp_files = [exact_match]
                    break
                temp_files = list(self.output_dir.glob(f"temp_audio_{task_id}.*"))
                if temp_files:
                    break
                if attempt < 3:
                    logger.warning(f"Downloaded file not found, retrying in 2s (attempt {attempt + 2}/4)...")
                    import time
                    time.sleep(2)
            if not temp_files:
                raise NetworkError("yt-dlp did not create an output file")

            # Move/rename to final path
            temp_file = temp_files[0]
            final_path = self.output_dir / f"{safe_title}.wav"

            # Convert to proper WAV format (16kHz, mono, 16-bit PCM)
            self._convert_to_wav(str(temp_file), str(final_path))

            # Clean up temp file
            if temp_file.exists():
                os.remove(str(temp_file))

            logger.info(f"Downloaded audio to: {final_path}")
            return str(final_path), title

        except subprocess.TimeoutExpired:
            self._cleanup_temp_files(task_id)
            raise NetworkError(f"Download timed out for URL: {url}")
        except subprocess.CalledProcessError as e:
            self._cleanup_temp_files(task_id)
            logger.error(f"yt-dlp error: {e.stderr}")
            raise NetworkError(f"Failed to download video: {e.stderr}")
        except FileNotFoundError:
            self._cleanup_temp_files(task_id)
            raise NetworkError("yt-dlp not found. Please ensure it is installed.")

    def _get_video_title(self, url: str, task_id: str = None) -> str:
        """Get the video title from URL using yt-dlp.

        Args:
            url: URL of the video.
            task_id: Unique task identifier for unique temp file. Falls back to
                a hash of the URL if not provided.

        Returns:
            Video title string.
        """
        import hashlib
        if task_id is None:
            task_id = hashlib.sha256(url.encode()).hexdigest()[:16]
        temp_output = str(self.output_dir / f"temp_title_{task_id}")
        cmd = [
            "yt-dlp",
            "--js-runtimes", "deno:/usr/local/bin/deno",
            "--remote-components", "ejs:github",
            *self._cookies_args(),  # bypass YouTube bot-detection on datacenter IPs
            *self._proxy_args(),  # route via residential proxy to avoid 403 on media
            *self._player_client_args(),  # pin the YouTube client; the default 403s
            "--get-title",
            "--output", temp_output,
            "--no-playlist",
            "--no-color",
            url
        ]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                timeout=60
            )
            title = result.stdout.strip()
            logger.info(f"Video title: {title}")
            return title if title else "video"
        except subprocess.CalledProcessError:
            return "video"
        finally:
            # Clean up temp file if it exists
            for f in self.output_dir.glob(f"temp_title_{task_id}.*"):
                try:
                    f.unlink()
                except OSError:
                    pass

    def _cleanup_temp_files(self, task_id: str) -> None:
        """Remove any temp files left behind by a failed download.

        Args:
            task_id: Task identifier for temp file names.
        """
        for pattern in [f"temp_audio_{task_id}.*", f"temp_title_{task_id}.*"]:
            for f in self.output_dir.glob(pattern):
                try:
                    f.unlink()
                except OSError:
                    pass

    def _sanitize_filename(self, filename: str) -> str:
        """Sanitize filename by removing/replacing invalid characters.

        Args:
            filename: Original filename.

        Returns:
            Sanitized filename safe for filesystem use.
        """
        # Replace spaces with underscores
        filename = filename.replace(" ", "_")
        # Remove or replace special characters
        valid_chars = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
        filename = "".join(c if c in valid_chars else "_" for c in filename)
        # Collapse multiple underscores
        while "__" in filename:
            filename = filename.replace("__", "_")
        # Limit length
        if len(filename) > 100:
            filename = filename[:100]
        return filename.lower()

    def _convert_to_wav(self, input_path: str, output_path: str) -> None:
        """Convert audio to proper WAV format (16kHz, mono, 16-bit PCM).

        Args:
            input_path: Path to input audio file.
            output_path: Path for output WAV file.
        """
        cmd = [
            "ffmpeg",
            "-i", input_path,
            "-vn",
            "-acodec", "pcm_s16le",
            "-ar", "16000",
            "-ac", "1",
            "-y",
            output_path
        ]

        try:
            subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True,
                timeout=300
            )
        except subprocess.CalledProcessError as e:
            logger.error(f"FFmpeg conversion error: {e.stderr}")
            # If conversion fails, try to just copy the file
            import shutil
            shutil.copy(input_path, output_path)
