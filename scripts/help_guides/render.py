#!/usr/bin/env python3
"""Package captured UI + cached narration as seekable MP4, captions and text.

Run narrate.py, capture.mjs --quick, capture.mjs, then this file. A manifest-only
mode lets frontend work proceed while the full-length capture runs.
"""
import argparse
import json
import os
import re
import subprocess
import textwrap
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = Path(os.environ.get('HELP_GUIDES_WORK', '/mnt/external/transcriber-help-guides-20261116'))
OUT = ROOT / 'frontend/public/guides'
MANIFEST = ROOT / 'frontend/src/data/helpGuides.json'
STAMP = '20261116'


def run(*args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)


def stamp(seconds):
    milliseconds = round(seconds * 1000)
    hours, milliseconds = divmod(milliseconds, 3600000)
    minutes, milliseconds = divmod(milliseconds, 60000)
    seconds, milliseconds = divmod(milliseconds, 1000)
    return f'{hours:02}:{minutes:02}:{seconds:02}.{milliseconds:03}'


def metadata(guides):
    result = []
    for g in guides:
        start = 0
        steps = []
        for s in g['steps']:
            steps.append({'title': s['title'], 'text': s['text'], 'start': round(start, 3)})
            start += s.get('seconds', s['speechSeconds'] + 1.2)
        prefix = f"/guides/{g['id']}-{STAMP}"
        result.append({**{k:g[k] for k in ('id','title','category','level','route','action','description')},
                       'seconds':round(g.get('mediaSeconds',start),3),'src':prefix+'.mp4','poster':prefix+'.jpg',
                       'captions':prefix+'.en.vtt','transcript':prefix+'.txt','steps':steps})
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps({'updated':'2026-11-16','guides':result}, indent=2)+'\n')


def encode(g):
    prefix = f"{g['id']}-{STAMP}"
    audio_path = WORK / (g['id']+'-narration.wav')
    with wave.open(g['steps'][0]['audio'],'rb') as first:
        params = first.getparams()
    with wave.open(str(audio_path),'wb') as out:
        out.setparams(params)
        for step in g['steps']:
            with wave.open(step['audio'],'rb') as source:
                assert source.getparams()[:3] == params[:3]
                raw = source.readframes(source.getnframes())
            needed = round(step['seconds']*params.framerate)*params.nchannels*params.sampwidth
            out.writeframes(raw + bytes(max(0,needed-len(raw))))
    info = json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','json',g['recording']]))
    trim = max(0,float(info['format']['duration'])-g['recordedSeconds'])
    clips=[]
    for i,step in enumerate(g['steps']):
        clip=WORK/f"{g['id']}-clip-{i}.mp4"
        clip_seconds=step['clipSeconds']
        # Show each real click/navigation, then freeze the result while its
        # narration finishes. Use identical encoding for accurate chapter seeks.
        run('ffmpeg','-v','error','-y','-ss',str(trim+step['recordingStart']),
            '-t',str(clip_seconds),'-i',g['recording'],
            '-vf',f"tpad=stop_mode=clone:stop_duration={step['seconds']}",
            '-t',str(step['seconds']),'-an','-c:v','libx264','-preset','fast','-crf','25',
            '-pix_fmt','yuv420p','-r','25','-g','50',str(clip))
        clips.append(clip)
    playlist=WORK/f"{g['id']}-clips.txt"
    playlist.write_text(''.join(f"file '{clip}'\n" for clip in clips))
    run('ffmpeg','-v','error','-y','-f','concat','-safe','0','-i',str(playlist),'-i',str(audio_path),
        '-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a','96k',
        '-af','loudnorm=I=-16:TP=-1.5:LRA=11','-ar','48000','-ac','1','-shortest','-movflags','+faststart',
        str(OUT/(prefix+'.mp4')))
    poster_step={'knowledge-library':3,'cv-projects':2,'website-assistant':4,
                 'studio-ai':1,'live-assistant':3,'tts-translator':3}.get(g['id'],0)
    run('ffmpeg','-v','error','-y','-i',str(WORK/f"{g['id']}-{poster_step}.png"),
        '-frames:v','1','-vf','scale=960:-2','-q:v','3',str(OUT/(prefix+'.jpg')))
    cues=['WEBVTT','']; full=[g['title'],'Updated November 16, 2026',
                           'Example workspace. Responses and processing are simulated.','']
    at = 0
    for step in g['steps']:
        full.extend([f"{stamp(at).split('.')[0]} — {step['title']}",step['text'],''])
        # Short readable cues follow the spoken scene. Durations are weighted
        # by word count rather than assigning a whole paragraph to one cue.
        phrases=re.split(r'(?<=[.!?])\s+',step['text'])
        total=sum(len(p.split()) for p in phrases)
        offset=0
        for phrase in phrases:
            length=step['speechSeconds']*len(phrase.split())/total
            cues.extend([f'{stamp(at+offset)} --> {stamp(at+offset+length)}',
                         '\n'.join(textwrap.wrap(phrase,width=64)),''])
            offset+=length
        at+=step['seconds']
    (OUT/(prefix+'.en.vtt')).write_text('\n'.join(cues)+'\n')
    (OUT/(prefix+'.txt')).write_text('\n'.join(full)+'\n')
    # Decode the whole output; metadata success alone misses corrupt tails.
    run('ffmpeg','-v','error','-i',str(OUT/(prefix+'.mp4')),'-f','null','-')
    media=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','json',str(OUT/(prefix+'.mp4'))]))
    g['mediaSeconds']=float(media['format']['duration'])
    print(f"Rendered and decoded {g['id']} ({g['mediaSeconds']:.1f}s)",flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--manifest-only',action='store_true')
    args=parser.parse_args()
    source=WORK/('narrated.json' if args.manifest_only else 'captured.json')
    guides=json.loads(source.read_text())
    if not args.manifest_only:
        expected=json.loads((Path(__file__).parent/'catalog.json').read_text())
        assert {g['id'] for g in guides}=={g['id'] for g in expected},'Capture all guides before publishing'
        OUT.mkdir(parents=True,exist_ok=True)
        for guide in guides:
            encode(guide)
    metadata(guides)


if __name__=='__main__':
    main()
