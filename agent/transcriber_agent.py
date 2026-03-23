#!/usr/bin/env python3
"""
Transcriber Agent - A Python client for the transcription service.

Usage:
    python transcriber_agent.py <command> [options]

Commands:
    file <path>           - Transcribe an audio/video file
    url <url>             - Transcribe a video URL
    status <task_id>      - Check transcription status
    process <text>         - Process transcript text
    summarize <text>       - Summarize transcript
    clean <text>           - Clean transcript
    actions <text>        - Extract action items
    translate <text> <lang> - Translate transcript
    outputs                - List output folders
    health                - Check service health
"""
import argparse
import json
import sys
import time
import requests
from pathlib import Path

API_BASE = "http://localhost:8002"


class TranscriberAgent:
    """AI Agent client for the Transcriber service."""

    def __init__(self, base_url: str = API_BASE):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()

    def health_check(self) -> dict:
        """Check if the transcription service is healthy."""
        response = self.session.get(f"{self.base_url}/health")
        response.raise_for_status()
        return response.json()

    def transcribe_file(self, file_path: str, source_name: str = None) -> dict:
        """Transcribe an audio/video file.

        Args:
            file_path: Path to the audio/video file
            source_name: Optional custom name for output folder

        Returns:
            Task response with task_id and status
        """
        file_path = Path(file_path)
        if not file_path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        with open(file_path, "rb") as f:
            files = {"file": (file_path.name, f)}
            data = {}
            if source_name:
                data["source_name"] = source_name

            response = self.session.post(
                f"{self.base_url}/transcribe/file",
                files=files,
                data=data
            )

        response.raise_for_status()
        return response.json()

    def transcribe_url(self, video_url: str, source_name: str = None) -> dict:
        """Transcribe a video URL.

        Args:
            video_url: URL of the video to transcribe
            source_name: Optional custom name for output folder

        Returns:
            Task response with task_id and status
        """
        payload = {"video_url": video_url}
        if source_name:
            payload["source_name"] = source_name

        response = self.session.post(
            f"{self.base_url}/transcribe/url",
            json=payload
        )

        response.raise_for_status()
        return response.json()

    def get_status(self, task_id: str) -> dict:
        """Get the status of a transcription task.

        Args:
            task_id: The task ID returned from transcribe_file or transcribe_url

        Returns:
            Task status response
        """
        response = self.session.get(f"{self.base_url}/status/{task_id}")
        response.raise_for_status()
        return response.json()

    def wait_for_completion(self, task_id: str, poll_interval: int = 2, timeout: int = 300) -> dict:
        """Wait for a transcription task to complete.

        Args:
            task_id: The task ID to wait for
            poll_interval: Seconds between status checks
            timeout: Maximum seconds to wait

        Returns:
            Completed task response

        Raises:
            TimeoutError: If task doesn't complete within timeout
        """
        start_time = time.time()
        while time.time() - start_time < timeout:
            status = self.get_status(task_id)
            print(f"Status: {status['status']}", file=sys.stderr)

            if status["status"] == "completed":
                return status
            elif status["status"] == "failed":
                raise RuntimeError(f"Task failed: {status.get('error', 'Unknown error')}")

            time.sleep(poll_interval)

        raise TimeoutError(f"Task {task_id} did not complete within {timeout} seconds")

    def process_transcript(self, transcript: str, action: str, language: str = None) -> dict:
        """Process a transcript with the specified action.

        Args:
            transcript: The transcript text to process
            action: Action to perform (summarise, clean, action_items, translate)
            language: Target language (required for translate action)

        Returns:
            Processing result
        """
        payload = {"transcript": transcript, "action": action}
        if language:
            payload["language"] = language

        response = self.session.post(
            f"{self.base_url}/transcribe/process",
            json=payload
        )

        response.raise_for_status()
        return response.json()

    def summarise(self, transcript: str) -> str:
        """Generate a summary of the transcript."""
        result = self.process_transcript(transcript, "summarise")
        return result["result"]

    def clean_transcript(self, transcript: str) -> str:
        """Clean the transcript."""
        result = self.process_transcript(transcript, "clean")
        return result["result"]

    def extract_action_items(self, transcript: str) -> str:
        """Extract action items from transcript."""
        result = self.process_transcript(transcript, "action_items")
        return result["result"]

    def translate(self, transcript: str, language: str) -> str:
        """Translate the transcript."""
        result = self.process_transcript(transcript, "translate", language)
        return result["result"]

    def list_outputs(self) -> list:
        """List all output folders."""
        response = self.session.get(f"{self.base_url}/outputs")
        response.raise_for_status()
        return response.json()


def main():
    parser = argparse.ArgumentParser(description="Transcriber Agent - AI-powered transcription client")
    parser.add_argument("--api", default=API_BASE, help=f"API base URL (default: {API_BASE})")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # health command
    subparsers.add_parser("health", help="Check service health")

    # outputs command
    subparsers.add_parser("outputs", help="List output folders")

    # file command
    file_parser = subparsers.add_parser("file", help="Transcribe an audio/video file")
    file_parser.add_argument("path", help="Path to the audio/video file")
    file_parser.add_argument("--name", help="Custom source name for output folder")
    file_parser.add_argument("--wait", action="store_true", help="Wait for completion")

    # url command
    url_parser = subparsers.add_parser("url", help="Transcribe a video URL")
    url_parser.add_argument("url", help="Video URL to transcribe")
    url_parser.add_argument("--name", help="Custom source name for output folder")
    url_parser.add_argument("--wait", action="store_true", help="Wait for completion")

    # status command
    status_parser = subparsers.add_parser("status", help="Check task status")
    status_parser.add_argument("task_id", help="Task ID to check")

    # process command
    process_parser = subparsers.add_parser("process", help="Process transcript text")
    process_parser.add_argument("text", help="Transcript text to process")
    process_parser.add_argument("--action", default="summarise",
                               choices=["summarise", "clean", "action_items", "translate"],
                               help="Action to perform")
    process_parser.add_argument("--language", help="Target language (for translate)")

    # summarize command
    summarize_parser = subparsers.add_parser("summarize", help="Summarize transcript")
    summarize_parser.add_argument("text", help="Transcript text to summarize")

    # clean command
    clean_parser = subparsers.add_parser("clean", help="Clean transcript")
    clean_parser.add_argument("text", help="Transcript text to clean")

    # actions command
    actions_parser = subparsers.add_parser("actions", help="Extract action items")
    actions_parser.add_argument("text", help="Transcript text to extract actions from")

    # translate command
    translate_parser = subparsers.add_parser("translate", help="Translate transcript")
    translate_parser.add_argument("text", help="Transcript text to translate")
    translate_parser.add_argument("language", help="Target language")

    args = parser.parse_args()
    agent = TranscriberAgent(base_url=args.api)

    try:
        if args.command == "health":
            result = agent.health_check()
            print(json.dumps(result, indent=2))

        elif args.command == "outputs":
            outputs = agent.list_outputs()
            print(json.dumps(outputs, indent=2))

        elif args.command == "file":
            result = agent.transcribe_file(args.path, args.name)
            print(json.dumps(result, indent=2))
            if args.wait:
                print("Waiting for completion...", file=sys.stderr)
                completed = agent.wait_for_completion(result["task_id"])
                print(json.dumps(completed, indent=2))

        elif args.command == "url":
            result = agent.transcribe_url(args.url, args.name)
            print(json.dumps(result, indent=2))
            if args.wait:
                print("Waiting for completion...", file=sys.stderr)
                completed = agent.wait_for_completion(result["task_id"])
                print(json.dumps(completed, indent=2))

        elif args.command == "status":
            result = agent.get_status(args.task_id)
            print(json.dumps(result, indent=2))

        elif args.command == "process":
            result = agent.process_transcript(args.text, args.action, args.language)
            print(result["result"])

        elif args.command == "summarize":
            result = agent.summarise(args.text)
            print(result)

        elif args.command == "clean":
            result = agent.clean_transcript(args.text)
            print(result)

        elif args.command == "actions":
            result = agent.extract_action_items(args.text)
            print(result)

        elif args.command == "translate":
            result = agent.translate(args.text, args.language)
            print(result)

        else:
            parser.print_help()

    except requests.exceptions.ConnectionError:
        print("Error: Cannot connect to transcription service.", file=sys.stderr)
        print("Make sure the service is running at http://localhost:8002", file=sys.stderr)
        sys.exit(1)
    except requests.exceptions.HTTPError as e:
        print(f"HTTP Error: {e}", file=sys.stderr)
        if e.response is not None:
            print(e.response.text, file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
