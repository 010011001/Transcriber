import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ArrowUpRight, Check, ChevronRight, Clock3, Download, Film, Maximize, Play, Search, Subtitles } from 'lucide-react';
import catalog from '../data/helpGuides.json';

export const helpGuides = catalog.guides;
const categories = ['All guides', 'Chat & knowledge', 'Transcription', 'Live & translation'];
const updated = new Date(`${catalog.updated}T00:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
export function guideTime(seconds: number) {
  return `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;
}

export default function HelpVideoGuides() {
  const [params, setParams] = useSearchParams();
  const selected = helpGuides.find(g => g.id === params.get('guide')) || helpGuides[0];
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('All guides');
  const [speed, setSpeed] = useState(1);
  const [error, setError] = useState(false);
  const [time, setTime] = useState(0);
  const player = useRef<HTMLVideoElement>(null);
  const playerSection = useRef<HTMLDivElement>(null);
  useEffect(() => { setError(false); setTime(0); }, [selected.id]);
  const filtered = helpGuides.filter(g =>
    (category === 'All guides' || g.category === category) &&
    `${g.title} ${g.description} ${g.steps.map(s => `${s.title} ${s.text}`).join(' ')}`.toLowerCase().includes(query.trim().toLowerCase())
  );
  const chapter = selected.steps.reduce((active, step, i) => time >= step.start ? i : active, 0);
  function choose(id: string) {
    player.current?.pause();
    if (selected.id === id && player.current) {
      player.current.currentTime = 0;
      if (error) player.current.load();
    }
    const next = new URLSearchParams(params); next.set('guide', id);
    setParams(next, { replace: true, preventScrollReset: true });
    setError(false); setTime(0);
    playerSection.current?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth', block: 'start' });
  }
  function jump(seconds: number) {
    if (!player.current || error) return;
    player.current.currentTime = seconds;
    setTime(seconds);
    // A browser can decline automatic playback while still allowing native
    // controls. Only a media loading/decoding error should show the fallback.
    void player.current.play().catch(() => {});
  }

  return <div className="space-y-7">
    <p className="max-w-3xl text-sm leading-relaxed">Choose a walkthrough. Narration, English captions and written steps are included. Use full screen to see smaller controls.</p>
    <label className="block text-xs font-semibold text-on-surface-variant">Choose a video guide
      <select value={selected.id} onChange={event => choose(event.target.value)} className="mt-2 block w-full rounded-xl border border-outline/30 bg-surface px-3 py-3 text-sm text-on-surface focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/10">
        {categories.slice(1).map(value => <optgroup key={value} label={value}>{helpGuides.filter(guide => guide.category === value).map(guide => <option key={guide.id} value={guide.id}>{guide.title} · {guideTime(guide.seconds)}</option>)}</optgroup>)}
      </select>
    </label>
    <div ref={playerSection} className="scroll-mt-24 overflow-hidden rounded-2xl border border-outline/25 bg-surface shadow-sm" aria-label="Selected video guide">
      <div className="flex flex-wrap items-start justify-between gap-4 px-5 py-5 sm:px-6">
        <div className="min-w-0">
          <p className="text-[11px] font-bold uppercase tracking-wider text-primary">Now playing · {selected.category}</p>
          <h3 className="mt-1 text-xl font-bold text-on-surface">{selected.title}</h3>
          <p className="mt-1 hidden max-w-2xl text-sm text-on-surface-variant sm:block">{selected.description}</p>
        </div>
        <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-surface-container px-3 py-1.5 text-xs font-semibold text-on-surface-variant"><Clock3 size={13}/>{guideTime(selected.seconds)}</span>
      </div>
      <div className="relative bg-[#111320]">
        <video key={selected.id} ref={player} className="block aspect-[8/5] w-full object-contain" controls preload="none" poster={selected.poster} playsInline
          aria-label={`${selected.title} — video guide`}
          onLoadedMetadata={() => { if (player.current) player.current.playbackRate = speed; }}
          onTimeUpdate={() => setTime(player.current?.currentTime || 0)}
          onError={() => setError(true)}>
          <source src={selected.src} type="video/mp4" />
          <track kind="captions" src={selected.captions} srcLang="en" label="English" default />
          Your browser cannot play this video. Use the written steps below.
        </video>
        {error && <div role="alert" className="absolute inset-x-4 top-4 rounded-xl bg-surface p-4 text-sm text-on-surface shadow-lg">
          <p className="font-semibold">The video could not load.</p>
          <p className="mt-1">You can still follow the written steps or download the video.</p>
          <button className="mt-3 font-semibold text-primary" onClick={() => { setError(false); player.current?.load(); }}>Try video again</button>
        </div>}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-outline/20 px-5 py-3 text-xs text-on-surface-variant">
        <span className="inline-flex items-center gap-1.5"><Subtitles size={15}/>English captions · Updated {updated}</span>
        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-2">Speed<select aria-label="Playback speed" value={speed} onChange={event => { const value = Number(event.target.value); setSpeed(value); if (player.current) player.current.playbackRate = value; }} className="rounded-md border border-outline/30 bg-surface px-2 py-1 text-on-surface">
            {[0.75, 1, 1.25, 1.5, 2].map(value => <option key={value} value={value}>{value}×</option>)}
          </select></label>
          <button className="inline-flex items-center gap-1.5 font-semibold hover:text-primary" onClick={() => { const video = player.current as (HTMLVideoElement & { webkitEnterFullscreen?: () => void }) | null; if (video?.requestFullscreen) void video.requestFullscreen().catch(() => {}); else video?.webkitEnterFullscreen?.(); }}><Maximize size={14}/>Full screen</button>
        </div>
      </div>
      <div className="space-y-4 px-5 py-5 sm:px-6">
        <div className="flex items-center justify-between gap-3"><h4 className="text-sm font-bold text-on-surface">Jump to a step</h4><a href={`?guide=${selected.id}#guides`} className="text-xs font-semibold text-primary hover:underline">Link to this guide</a></div>
        <ol className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {selected.steps.map((step, i) => <li key={step.title}><button type="button" onClick={() => jump(step.start)} aria-current={i === chapter ? 'step' : undefined} className={`flex min-h-12 w-full items-center gap-3 rounded-xl border px-3 py-2.5 text-left text-xs transition-colors ${i === chapter ? 'border-primary/30 bg-primary/5 text-primary' : 'border-outline/20 text-on-surface-variant hover:border-primary/30 hover:bg-primary/5'}`}><span className="shrink-0 font-mono font-semibold">{guideTime(step.start)}</span><span className="font-semibold">{step.title}</span></button></li>)}
        </ol>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-3 text-xs font-semibold">
          <Link to={selected.route} className="inline-flex items-center gap-1 text-primary hover:underline">{selected.action}<ArrowUpRight size={14}/></Link>
          <a href={selected.transcript} download className="inline-flex items-center gap-1 text-on-surface-variant hover:text-primary"><Download size={13}/>Download written steps</a>
          <a href={selected.captions} download className="inline-flex items-center gap-1 text-on-surface-variant hover:text-primary"><Subtitles size={13}/>Download captions</a>
          <a href={selected.src} download className="inline-flex items-center gap-1 text-on-surface-variant hover:text-primary"><Film size={13}/>Download video</a>
        </div>
        <details className="rounded-xl border border-outline/20 bg-surface-container-low px-4 py-3">
          <summary className="cursor-pointer text-sm font-semibold text-on-surface">Read the full walkthrough</summary>
          <ol className="mt-5 space-y-5">{selected.steps.map((step, i) => <li key={step.title}><h5 className="text-sm font-bold text-on-surface">{i + 1}. {step.title}</h5><p className="mt-1 text-sm leading-relaxed text-on-surface-variant">{step.text}</p></li>)}</ol>
        </details>
        <p className="text-[11px] leading-relaxed text-on-surface-variant">Recorded in an example workspace with simulated processing and responses. No customer information is shown. Processing times and plan availability can vary.</p>
      </div>
    </div>

    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3"><h3 className="text-base font-bold text-on-surface">Find a walkthrough</h3><p className="text-xs text-on-surface-variant" role="status">{filtered.length} of {helpGuides.length} guides</p></div>
      <label className="relative block"><Search size={16} className="absolute left-3.5 top-3.5 text-on-surface-variant"/><span className="sr-only">Search video guides</span><input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Try CV upload, project files, YouTube or summaries…" className="w-full rounded-xl border border-outline/30 bg-surface py-3 pl-10 pr-4 text-sm text-on-surface placeholder:text-on-surface-variant/60 focus:border-primary focus:outline-none focus:ring-2 focus:ring-primary/10"/></label>
      <div className="flex flex-wrap gap-2" aria-label="Guide categories">{categories.map(value => <button key={value} type="button" aria-pressed={category === value} onClick={() => setCategory(value)} className={`rounded-full border px-3.5 py-2 text-xs font-semibold transition-colors ${category === value ? 'border-primary bg-primary text-on-primary' : 'border-outline/25 bg-surface text-on-surface-variant hover:border-primary/30'}`}>{value}</button>)}</div>
      {filtered.length === 0 ? <div className="rounded-xl border border-outline/25 bg-surface p-6 text-sm"><p>No matching video guides.</p><button className="mt-2 font-semibold text-primary" onClick={() => { setQuery(''); setCategory('All guides'); }}>Clear filters</button></div> :
        <div role="group" aria-label="Video guide results" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{filtered.map(guide => <button type="button" key={guide.id} onClick={() => choose(guide.id)} aria-pressed={selected.id === guide.id} className={`group overflow-hidden rounded-xl border bg-surface text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary ${selected.id === guide.id ? 'border-primary/50 ring-1 ring-primary/15' : 'border-outline/25 hover:border-primary/40'}`}>
          <div className="relative aspect-video overflow-hidden bg-surface-container"><img src={guide.poster} alt="" width="960" height="600" loading="lazy" className="h-full w-full object-cover"/><span className="absolute inset-0 bg-gradient-to-t from-black/60 to-transparent"/><span className="absolute bottom-3 left-3 inline-flex items-center gap-1.5 rounded-full bg-white px-2.5 py-1 text-[10px] font-bold text-[#4036b5]">{selected.id === guide.id ? <Check size={12}/> : <Play size={12}/>} {selected.id === guide.id ? 'Selected' : 'Watch guide'}</span><span className="absolute bottom-3 right-3 rounded bg-black/65 px-1.5 py-0.5 font-mono text-[11px] text-white">{guideTime(guide.seconds)}</span></div>
          <div className="p-4"><p className="text-[10px] font-semibold uppercase tracking-wide text-primary">{guide.category} · {guide.level}</p><h4 className="mt-1 flex items-start justify-between gap-2 text-sm font-bold text-on-surface">{guide.title}<ChevronRight size={15} className="mt-0.5 shrink-0 text-on-surface-variant"/></h4><p className="mt-1.5 text-xs leading-relaxed text-on-surface-variant">{guide.description}</p></div>
        </button>)}</div>}
    </div>
  </div>;
}
