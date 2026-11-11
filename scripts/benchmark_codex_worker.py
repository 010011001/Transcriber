"""Time synthetic concurrent Studio cards against the configured Codex worker.

No customer data, database writes or application credits. Uses model allowance.
"""
import argparse
import concurrent.futures
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    from app.config import settings
    from app.services.codex_client import CodexClient
    from app.services.ollama_processor import OllamaProcessor
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jobs', type=int, default=4, choices=range(1, 9))
    parser.add_argument('--socket', help='Optional isolated worker socket')
    parser.add_argument('--with-live', action='store_true', help='Also time a live assistant during the batch')
    args = parser.parse_args()
    if settings.LLM_PROVIDER != 'codex':
        raise RuntimeError('Active provider is not Codex')
    if args.socket:
        settings.CODEX_WORKER_SOCKET = args.socket
    meeting = ('Maya and Omar approved a pilot budget of $5,000. Leah will complete the security review by Friday. '
               'Omar will send the revised proposal by Thursday. The vendor agreement remains unsigned. '
               'The launch date is provisional until the security review is complete. ')
    transcript = '\n'.join(f'Agenda discussion {i+1}: ' + meeting for i in range(30))
    start = time.monotonic()
    def run(i):
        began = time.monotonic()
        output = OllamaProcessor().generate_synthesis_card('summary', 'Summary', 'meeting', transcript)
        assert ('5,000' in output or '5000' in output) and 'Friday' in output
        return {'job': i, 'seconds': round(time.monotonic() - began, 2), 'output_words': len(output.split())}
    live_result = None
    def live():
        from app.services.coach_service import MODE_CONFIG, _call_ollama_sync
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if CodexClient().status()['active']['batch']:
                break
            time.sleep(.02)
        system, user = MODE_CONFIG['interview'].build_prompt(
            'Can you tell me about a project where you improved reliability?',
            'We are discussing a software engineering role.',
            'I built monitoring and automated deployment checks for an internal Python service. '
            'I worked with the support team to document common failures.')
        began = time.monotonic()
        answer = _call_ollama_sync(system, user)
        assert answer
        return {'seconds': round(time.monotonic() - began, 2), 'output_words': len(answer.split())}
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs + 1) as executor:
        futures = [executor.submit(run, i) for i in range(1, args.jobs + 1)]
        live_future = executor.submit(live) if args.with_live else None
        results = [future.result() for future in futures]
        if live_future:
            live_result = live_future.result()
    print(json.dumps({'concurrent_studio_jobs': args.jobs, 'transcript_chars': len(transcript),
                      'total_seconds': round(time.monotonic() - start, 2), 'jobs': results,
                      'live_assistant_during_batch': live_result,
                      'worker_status': CodexClient().status()}), flush=True)


if __name__ == '__main__':
    main()
