import { useEffect, useRef, useState, type FormEvent } from "react";

import { Icon } from "../components/icons";
import { PageTitle } from "../components/Layout";
import { FileDrop, ShortResult } from "../components/media";
import { Recorder } from "../components/Recorder";
import { TranscriptEditor } from "../components/TranscriptEditor";
import { Alert, Button, Card, ProgressBar, SectionTitle, Segmented, Spinner } from "../components/ui";
import { api, upload, type Job, type Project, type Script, type Segment, type StockResult, type Transcript } from "../lib/api";
import { active, fmtDuration, useAsync, usePolling } from "../lib/hooks";
import { useSession } from "../lib/session";

const VIDEO_ACCEPT = ".mp4,.mov,.mkv,.webm,.m4v,.avi,video/*";
const VOICE_ACCEPT = ".webm,.mp3,.wav,.m4a,.ogg,.mp4,audio/*";
const MAX_VOICE_SECONDS = 90;

const words = (s: string) => s.split(/\s+/).filter(Boolean).length;
const scriptText = (s: Script) => [s.hook, ...s.lines, s.cta].filter(Boolean).join(" ");

// ---------------------------------------------------------------- 1. script

function ScriptEditor({ project, onSaved }: { project: Project; onSaved: (p: Project) => void }) {
  const [draft, setDraft] = useState<Script>(project.script ?? { hook: "", lines: [""], cta: "" });
  const [savedFlag, setSavedFlag] = useState(false);
  const { busy, error, run } = useAsync();
  const total = words(draft.hook) + draft.lines.reduce((a, l) => a + words(l), 0) + words(draft.cta);
  const dirty = JSON.stringify(draft) !== JSON.stringify(project.script);
  const over = total > project.max_words;

  const save = async (e: FormEvent) => {
    e.preventDefault();
    const p = await run(() => api<Project>(`/create/${project.project.id}/script`, {
      method: "PATCH", json: { ...draft, lines: draft.lines.filter((l) => l.trim()) },
    }));
    if (p) {
      onSaved(p);
      setDraft(p.script!);
      setSavedFlag(true);
      window.setTimeout(() => setSavedFlag(false), 2500);
    }
  };

  const setLine = (i: number, v: string) => setDraft({ ...draft, lines: draft.lines.map((l, j) => (j === i ? v : l)) });

  return (
    <Card>
      <SectionTitle step={1} title="Script" hint="Edit freely. The hook is what people hear in the first 3 seconds."
        right={<span className={`rounded-full px-3 py-1 text-sm font-semibold ${over ? "bg-red-100 text-red-800" : "bg-slate-100 text-slate-700"}`}>
          {total} / {project.max_words} words
        </span>} />
      <form onSubmit={save} className="space-y-4">
        <div>
          <label htmlFor="hook" className="text-sm font-medium text-slate-800">Hook <span className="font-normal text-slate-500">(max 12 words)</span></label>
          <input id="hook" value={draft.hook} onChange={(e) => setDraft({ ...draft, hook: e.target.value })} maxLength={300}
            className={`mt-1.5 block w-full rounded-xl border px-3 py-2.5 text-lg font-semibold focus:outline-none focus:ring-2 focus:ring-brand-600/20 ${words(draft.hook) > 12 ? "border-red-400" : "border-slate-300 focus:border-brand-600"}`} />
        </div>
        <fieldset className="space-y-2">
          <legend className="text-sm font-medium text-slate-800">Lines</legend>
          {draft.lines.map((l, i) => (
            <div key={i} className="flex gap-2">
              <span className="mt-2.5 w-6 shrink-0 text-right text-sm text-slate-500">{i + 1}</span>
              <label className="sr-only" htmlFor={`line-${i}`}>Line {i + 1}</label>
              <textarea id={`line-${i}`} rows={2} value={l} onChange={(e) => setLine(i, e.target.value)} maxLength={300}
                className="block w-full resize-y rounded-xl border border-slate-300 px-3 py-2 text-base focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/20" />
              <button type="button" aria-label={`Remove line ${i + 1}`} disabled={draft.lines.length <= 1}
                onClick={() => setDraft({ ...draft, lines: draft.lines.filter((_, j) => j !== i) })}
                className="h-11 w-11 shrink-0 rounded-xl text-slate-500 hover:bg-slate-100 hover:text-red-700 disabled:opacity-30">
                <Icon name="x" className="mx-auto h-4 w-4" />
              </button>
            </div>
          ))}
          {draft.lines.length < 15 && (
            <Button type="button" variant="ghost" icon="plus" onClick={() => setDraft({ ...draft, lines: [...draft.lines, ""] })}>Add line</Button>
          )}
        </fieldset>
        <div>
          <label htmlFor="cta" className="text-sm font-medium text-slate-800">Call to action</label>
          <input id="cta" value={draft.cta} onChange={(e) => setDraft({ ...draft, cta: e.target.value })} maxLength={300}
            className="mt-1.5 block w-full rounded-xl border border-slate-300 px-3 py-2.5 text-base focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/20" />
        </div>
        {error && <Alert>{error}</Alert>}
        <div className="flex items-center gap-3">
          <Button type="submit" variant="secondary" loading={busy} disabled={!dirty || over}>Save script</Button>
          {savedFlag && <span className="flex items-center gap-1 text-sm text-emerald-700"><Icon name="check" className="h-4 w-4" />Saved</span>}
          {dirty && !savedFlag && <span className="text-sm text-slate-600">Unsaved changes</span>}
        </div>
      </form>
    </Card>
  );
}

// ---------------------------------------------------------------- 2. voice

function VoiceStep({ project, refresh }: { project: Project; refresh: () => Promise<void> }) {
  const pid = project.project.id;
  const latest = project.voice.latest;
  const working = latest ? active(latest.status) : false;
  const [tab, setTab] = useState<"record" | "upload" | "tts">("record");
  const [pct, setPct] = useState<number | null>(null);
  const { busy, error, run } = useAsync();

  const send = async (blob: Blob, filename: string) => {
    setPct(0);
    await run(() => upload<Job>(`/create/${pid}/voice`, blob, filename, setPct));
    setPct(null);
    await refresh();
  };
  const tts = async () => {
    await run(() => api<Job>(`/create/${pid}/tts`, { json: {} }));
    await refresh();
  };

  const readyJob = project.voice.ready && latest?.status === "done" ? latest : null;
  return (
    <Card>
      <SectionTitle step={2} title="Voice" hint="Your own voice sounds best. We time the captions to your real audio." />
      {working && latest && (
        <div className="mb-4">
          <ProgressBar value={latest.progress} label={latest.status === "queued" ? "Waiting for the worker" : "Cleaning up audio and timing every word"} />
        </div>
      )}
      {latest?.status === "failed" && <div className="mb-4"><Alert>{latest.error}</Alert></div>}
      {project.voice.ready && project.voice.url && (
        <div className="mb-5 space-y-2 rounded-xl border border-emerald-200 bg-emerald-50 p-4">
          <p className="flex items-center gap-2 text-sm font-semibold text-emerald-900">
            <Icon name="check" className="h-4 w-4" /> Voice ready{readyJob?.result.duration ? ` · ${fmtDuration(readyJob.result.duration)}` : ""}
          </p>
          <audio src={`${project.voice.url}?v=${project.voice.ready_job_id}`} controls className="w-full" aria-label="Voice track" />
          {readyJob?.result.warning && <p className="text-sm text-amber-900">{readyJob.result.warning}</p>}
        </div>
      )}
      {!working && (
        <>
          <div className="mb-4">
            <Segmented label="Voice source" value={tab} onChange={setTab}
              options={[{ value: "record", label: "Record" }, { value: "upload", label: "Upload" },
                ...(project.tts.available ? [{ value: "tts" as const, label: "AI voice" }] : [])]} />
          </div>
          {tab === "record" && (
            <Recorder maxSeconds={MAX_VOICE_SECONDS} script={project.script ? scriptText(project.script) : undefined} onUse={send} busy={busy} />
          )}
          {tab === "upload" && (pct === null
            ? <FileDrop accept={VOICE_ACCEPT} label="Choose an audio file" hint={`WebM, MP3, WAV, M4A or OGG · up to ${MAX_VOICE_SECONDS} s`} onFile={(f) => send(f, f.name)} />
            : <ProgressBar value={pct} label="Uploading" />)}
          {tab === "tts" && (
            <div className="space-y-3">
              <Alert kind="warning">The AI voice (Kokoro, runs on our machine) is understandable but can sound robotic, and English words may be mispronounced. Your own recording will sound much more natural.</Alert>
              <Button onClick={tts} loading={busy} icon="wand">Generate AI voice from the script</Button>
            </div>
          )}
          {error && <div className="mt-3"><Alert>{error}</Alert></div>}
        </>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- 3. captions

/** Fix mis-heard caption words of the current voice; the next Update video burns them in. */
function CaptionsStep({ project }: { project: Project }) {
  const pid = project.project.id;
  const vid = project.voice.ready_job_id;
  const [t, setT] = useState<Transcript | null>(null);
  const [error, setError] = useState<string | null>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const stopAt = useRef<number | null>(null);

  useEffect(() => {  // reload whenever the project gets a new voice
    setT(null);
    if (!vid) return;
    api<Transcript>(`/create/${pid}/captions`).then(setT).catch((e) => setError(e.message));
  }, [pid, vid]);

  if (!vid) return null;
  const play = (s: Segment) => {
    const a = audio.current;
    if (!a) return;
    stopAt.current = s.end;
    a.currentTime = s.start;
    a.play().catch(() => undefined);
  };
  return (
    <div className="space-y-2">
      <audio ref={audio} src={`${project.voice.url}?v=${vid}`} preload="metadata" className="hidden"
        onTimeUpdate={(e) => { if (stopAt.current !== null && e.currentTarget.currentTime >= stopAt.current) { e.currentTarget.pause(); stopAt.current = null; } }} />
      {error && <Alert>{error}</Alert>}
      {t ? (
        <TranscriptEditor endpoint={`/create/${pid}/captions`} transcript={t} onSaved={setT} onSeek={play} step={3}
          title="Fix caption words"
          hint="These are the words shown on screen. Click a time to hear that line, fix any word that was misheard, keep the same number of words per line."
          savedNote={<>Saved. Click <b>Update video</b> below to burn the corrected captions in.</>} />
      ) : !error && <Card><Spinner /></Card>}
    </div>
  );
}

// ---------------------------------------------------------------- 4. visuals

function StockPicker({ pid, room, onAdded }: { pid: number; room: number; onAdded: () => Promise<void> }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<StockResult[] | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const search = useAsync();
  const add = useAsync();

  const doSearch = async (e: FormEvent) => {
    e.preventDefault();
    const r = await search.run(() => api<{ results: StockResult[] }>(`/create/stock?q=${encodeURIComponent(q)}`));
    if (r) { setResults(r.results); setPicked([]); }
  };
  const toggle = (id: number) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : p.length < room ? [...p, id] : p));
  const addPicked = async () => {
    const r = await add.run(() => api(`/create/${pid}/stock`, { json: { ids: picked } }));
    if (r) { setPicked([]); await onAdded(); }
  };

  return (
    <div className="space-y-4">
      <form onSubmit={doSearch} className="flex gap-2">
        <label htmlFor="stockq" className="sr-only">Search stock videos</label>
        <input id="stockq" value={q} onChange={(e) => setQ(e.target.value)} minLength={2} required placeholder="Search Pexels, e.g. chai, city, laptop"
          className="block w-full rounded-xl border border-slate-300 px-3 py-2.5 text-base focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/20" />
        <Button type="submit" variant="secondary" icon="search" loading={search.busy}>Search</Button>
      </form>
      {search.error && <Alert>{search.error}</Alert>}
      {results && results.length === 0 && <p className="text-sm text-slate-600">No videos found. Try another word.</p>}
      {results && results.length > 0 && (
        <>
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-4 lg:grid-cols-5">
            {results.map((r) => {
              const on = picked.includes(r.id);
              return (
                <button key={r.id} type="button" onClick={() => toggle(r.id)} aria-pressed={on}
                  className={`group relative aspect-[9/16] overflow-hidden rounded-xl border-2 ${on ? "border-brand-600" : "border-transparent"}`}>
                  <img src={r.image} alt={`Stock video by ${r.author}`} loading="lazy" className="h-full w-full object-cover" />
                  <span className="absolute inset-x-0 bottom-0 bg-black/60 px-1.5 py-1 text-left text-[11px] text-white">{r.author} · {r.duration}s</span>
                  {on && <span className="absolute right-1.5 top-1.5 rounded-full bg-brand-600 p-1 text-white"><Icon name="check" className="h-3.5 w-3.5" /></span>}
                </button>
              );
            })}
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={addPicked} disabled={!picked.length} loading={add.busy} icon="plus">Add {picked.length || ""} selected</Button>
            <span className="text-sm text-slate-600">Videos from <a className="underline" href="https://www.pexels.com" target="_blank" rel="noreferrer">Pexels</a>. We credit each author on your result.</span>
          </div>
          {add.busy && <p className="text-sm text-slate-600">Downloading the clips to our machine...</p>}
          {add.error && <Alert>{add.error}</Alert>}
        </>
      )}
    </div>
  );
}

function VisualsStep({ project, refresh }: { project: Project; refresh: () => Promise<void> }) {
  const pid = project.project.id;
  const room = project.max_visuals - project.visuals.length;
  const [pct, setPct] = useState<number | null>(null);
  const { error, run } = useAsync();
  const del = useAsync();

  const send = async (f: File) => {
    setPct(0);
    await run(() => upload(`/create/${pid}/visuals`, f, f.name, setPct));
    setPct(null);
    await refresh();
  };
  const remove = async (n: number) => {
    await del.run(() => api(`/create/${pid}/visuals/${n}`, { method: "DELETE" }));
    await refresh();
  };

  return (
    <Card>
      <SectionTitle step={4} title="Visuals (optional)" hint={project.visuals.length ? `Your clips change between lines and loop if shorter than the voice (max ${project.max_visuals}).` : "Optional. Without clips we animate your script automatically. Add your own clips or screen recordings to use them instead."} />
      {project.visuals.length > 0 && (
        <ul className="mb-5 grid grid-cols-3 gap-3 sm:grid-cols-5">
          {project.visuals.map((v) => (
            <li key={`${v.n}-${v.url}`} className="space-y-1.5">
              <video src={`${v.url}#t=0.5`} muted playsInline preload="metadata" className="aspect-[9/16] w-full rounded-xl bg-slate-900 object-cover" aria-label={`Visual ${v.n}`} />
              <div className="flex items-center justify-between gap-1 text-xs text-slate-600">
                <span>{v.n}. {v.portrait ? "Portrait" : "Landscape"} · {Math.round(v.duration)}s</span>
                <button onClick={() => remove(v.n)} aria-label={`Remove visual ${v.n}`} className="rounded-lg p-2 text-slate-500 hover:bg-red-50 hover:text-red-700">
                  <Icon name="trash" className="h-4 w-4" />
                </button>
              </div>
              {v.attribution && <p className="truncate text-xs text-slate-500">{v.attribution.text}</p>}
            </li>
          ))}
        </ul>
      )}
      {room > 0 ? (
        <div className="space-y-6">
          {pct === null
            ? <FileDrop accept={VIDEO_ACCEPT} label="Upload a clip or screen recording" hint="Portrait clips fill the screen; landscape ones get a blurred background." onFile={send} />
            : <ProgressBar value={pct} label="Uploading" />}
          {project.stock.available ? (
            <div>
              <h3 className="mb-3 text-base">Or pick free stock footage</h3>
              <StockPicker pid={pid} room={room} onAdded={refresh} />
            </div>
          ) : (
            <Alert kind="info">Stock footage search is off for now (Pexels has paused new API keys). Upload your own clips or screen recordings.</Alert>
          )}
        </div>
      ) : (
        <p className="text-sm text-slate-600">Maximum of {project.max_visuals} visuals reached. Remove one to add another.</p>
      )}
      {(error || del.error) && <div className="mt-3"><Alert>{error || del.error}</Alert></div>}
    </Card>
  );
}

// ---------------------------------------------------------------- 4. render

function stageLabel(r: Job): string {
  if (r.status === "queued") return "Waiting for the worker";
  if (r.kind === "create_auto") {
    if (r.progress < 40) return "Recording the AI voice";
    if (r.progress < 52) return "Drawing the graphics for each line";
    return "Adding captions and rendering the video";
  }
  return r.progress < 35 ? "Preparing graphics and captions" : "Rendering the video";
}

/** Top of the page: the Short being made / the finished Short, with one-click remake. */
function ResultCard({ project, refresh }: { project: Project; refresh: () => Promise<void> }) {
  const { me } = useSession();
  const { busy, error, run, setError } = useAsync();
  const latest = project.renders[0];
  const pid = project.project.id;
  useEffect(() => {  // a failed auto-start at creation time (no credits, another job running)
    const e = sessionStorage.getItem(`auto_error_${pid}`);
    if (e) { setError(e); sessionStorage.removeItem(`auto_error_${pid}`); }
  }, [pid, setError]);
  const auto = async () => {
    await run(() => api<Job>(`/create/${pid}/auto`, { json: {} }));
    await refresh();
  };
  const working = latest && active(latest.status);
  const clip = latest?.status === "done" ? latest.result.clips?.[0] : undefined;

  return (
    <Card className="border-brand-200">
      {working && latest && (
        <div className="space-y-3">
          <h2 className="text-lg">Making your Short...</h2>
          <ProgressBar value={latest.progress} label={stageLabel(latest)} />
          <p className="text-sm text-slate-600">About a minute. You can leave this page; it keeps going.</p>
        </div>
      )}
      {!working && clip && latest && (
        <div className="grid gap-5 sm:grid-cols-[minmax(0,260px)_1fr]">
          <ShortResult url={clip.url} title={project.topic} size={clip.size_bytes} sub={`${clip.duration.toFixed(0)} s`} />
          <div className="space-y-3 text-sm text-slate-700">
            <h2 className="text-lg text-slate-900">Your Short is ready</h2>
            <p>Watch it, then change anything below: edit the script, record your own voice or add your own clips.
              Click <b>Update video</b> when you're done.</p>
            {latest.result.visuals_mode === "auto" && latest.result.headlines && (
              <p className="text-slate-600">Graphics made from your script: {latest.result.headlines.join(" · ")}</p>
            )}
            {latest.result.warning && <p className="text-amber-900">{latest.result.warning}</p>}
            {(latest.result.attribution?.length ?? 0) > 0 && (
              <ul className="space-y-1">
                {latest.result.attribution!.map((a, i) => (
                  <li key={i}>Video by <a className="underline" href={a.author_url} target="_blank" rel="noreferrer">{a.author}</a> on{" "}
                    <a className="underline" href={a.pexels_url} target="_blank" rel="noreferrer">Pexels</a></li>
                ))}
              </ul>
            )}
            <Button variant="secondary" icon="wand" onClick={auto} loading={busy}>
              Remake with a new AI voice ({project.credits_per_short} credits)
            </Button>
          </div>
        </div>
      )}
      {!working && !clip && (
        <div className="space-y-3">
          <h2 className="text-lg">{latest?.status === "failed" ? "That didn't work" : "Make the video automatically"}</h2>
          {latest?.status === "failed" && <Alert>{latest.error} No credits were used.</Alert>}
          <p className="text-sm text-slate-600">AI voice + graphics from your script + captions, in one go.</p>
          <Button icon="sparkles" onClick={auto} loading={busy}>
            Make my video ({project.credits_per_short} credits, you have {me?.credits_available ?? "–"})
          </Button>
        </div>
      )}
      {error && <div className="mt-3"><Alert>{error}</Alert></div>}
    </Card>
  );
}

/** Re-render with whatever was edited (own voice, own clips, captions...). */
function RenderStep({ project, refresh }: { project: Project; refresh: () => Promise<void> }) {
  const { me } = useSession();
  const [caption, setCaption] = useState<"roman" | "original">("roman");
  const { busy, error, run } = useAsync();
  const go = async () => {
    await run(() => api<Job>(`/create/${project.project.id}/render`, { json: { caption_script: caption } }));
    await refresh();
  };
  const busyRender = project.renders.some((r) => active(r.status));
  const older = project.renders.filter((r) => r.status === "done").slice(1);

  return (
    <Card>
      <SectionTitle step={5} title="Update video" hint={`Uses your current script, voice and visuals (automatic graphics if you added no clips). ${project.credits_per_short} credits, only if it succeeds.`} />
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm font-medium text-slate-800">Captions</span>
        <Segmented label="Caption script" value={caption} onChange={setCaption}
          options={[{ value: "roman", label: "Roman Hinglish" }, { value: "original", label: "As transcribed" }]} />
      </div>
      {!project.voice.ready && <p className="mt-3 text-sm text-slate-600">Add a voice first (or click Make my video above).</p>}
      {error && <div className="mt-3"><Alert>{error}</Alert></div>}
      <Button onClick={go} loading={busy} disabled={!project.voice.ready || busyRender} icon="film" className="mt-4 w-full sm:w-auto">
        Update video ({project.credits_per_short} credits, you have {me?.credits_available ?? "–"})
      </Button>
      {older.length > 0 && (
        <details className="mt-5 text-sm">
          <summary className="text-slate-700">Earlier versions ({older.length})</summary>
          <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3">
            {older.map((r) => r.result.clips?.[0] && (
              <ShortResult key={r.id} url={r.result.clips[0].url} title={`Version #${r.id}`} size={r.result.clips[0].size_bytes} />
            ))}
          </div>
        </details>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- page

const needsPoll = (p: Project) => (p.voice.latest ? active(p.voice.latest.status) : false) || p.renders.some((r) => active(r.status));

export function CreateProject({ id }: { id: number }) {
  const { refreshMe } = useSession();
  const { data: project, error, refresh, setData } = usePolling(() => api<Project>(`/create/${id}`), needsPoll);

  // credits change when a render finishes (or is queued): keep the header pill right
  const doneRenders = project?.renders.filter((r) => r.status === "done").length ?? 0;
  const prev = useRef(doneRenders);
  useEffect(() => {
    if (doneRenders !== prev.current) refreshMe();
    prev.current = doneRenders;
  }, [doneRenders, refreshMe]);

  const refreshAll = async () => {
    await refresh();
    await refreshMe();
  };

  if (error && !project) return <Alert>{error}</Alert>;
  if (!project) return <div className="flex justify-center py-20 text-slate-500"><Spinner className="h-6 w-6" /></div>;

  return (
    <div>
      <PageTitle title={project.topic} subtitle={project.pasted ? `Your script · about ${project.length_seconds} s` : `${project.tone[0].toUpperCase()}${project.tone.slice(1)} · ${project.length_seconds} s Short`} />
      <div className="mx-auto max-w-3xl space-y-6">
        <ResultCard project={project} refresh={refreshAll} />
        <h2 className="pt-2 text-xl">Edit your Short</h2>
        <ScriptEditor project={project} onSaved={setData} />
        <VoiceStep project={project} refresh={refreshAll} />
        <CaptionsStep project={project} />
        <VisualsStep project={project} refresh={refreshAll} />
        <RenderStep project={project} refresh={refreshAll} />
      </div>
    </div>
  );
}
