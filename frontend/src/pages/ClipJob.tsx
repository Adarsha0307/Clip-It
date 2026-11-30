import { useEffect, useMemo, useRef, useState } from "react";

import { Icon } from "../components/icons";
import { PageTitle } from "../components/Layout";
import { RangePlayer, ShortResult, type RangePlayerHandle } from "../components/media";
import { Alert, Badge, Button, Card, EmptyState, ProgressBar, SectionTitle, Segmented, Spinner, StatusBadge } from "../components/ui";
import { api, ApiError, type Job, type Segment, type Suggestions, type Transcript } from "../lib/api";
import { active, fmtDuration, fmtTime, useAsync, usePolling } from "../lib/hooks";
import { useSession } from "../lib/session";

const MIN_LEN = 3;
const MAX_LEN = 60;

// ---------------------------------------------------------------- transcript editor

function TranscriptEditor({ jobId, transcript, onSaved, onSeek }: {
  jobId: number; transcript: Transcript; onSaved: (t: Transcript) => void; onSeek: (s: Segment) => void;
}) {
  const [edits, setEdits] = useState<Record<number, string>>({});
  const { busy, error, run } = useAsync();
  const [saved, setSaved] = useState(false);

  const problems = useMemo(() => {
    const out: Record<number, string> = {};
    for (const [id, text] of Object.entries(edits)) {
      const seg = transcript.segments.find((s) => s.id === Number(id));
      if (!seg) continue;
      const n = text.split(/\s+/).filter(Boolean).length;
      if (n !== seg.words.length) out[seg.id] = `Keep exactly ${seg.words.length} words (now ${n}), so captions stay in sync.`;
    }
    return out;
  }, [edits, transcript]);

  const dirty = Object.keys(edits).length > 0;
  const save = async () => {
    const segments = Object.entries(edits).map(([id, text]) => ({ id: Number(id), words: text.split(/\s+/).filter(Boolean) }));
    const t = await run(() => api<Transcript>(`/jobs/${jobId}/transcript`, { method: "PATCH", json: { segments } }));
    if (t) {
      setEdits({});
      onSaved(t);
      setSaved(true);
      window.setTimeout(() => setSaved(false), 2500);
    }
  };

  return (
    <Card>
      <SectionTitle title="Transcript" hint="Fix misheard words. Each line keeps its number of words so every caption stays on time."
        right={
          <div className="flex items-center gap-2">
            {saved && <span className="flex items-center gap-1 text-sm text-emerald-700"><Icon name="check" className="h-4 w-4" />Saved</span>}
            <Button onClick={save} disabled={!dirty || Object.keys(problems).length > 0} loading={busy} variant="secondary">Save changes</Button>
          </div>
        } />
      {error && <div className="mb-3"><Alert>{error}</Alert></div>}
      <ol className="max-h-[32rem] space-y-2 overflow-y-auto pr-1">
        {transcript.segments.map((s) => {
          const value = edits[s.id] ?? s.words.map((w) => w.w).join(" ");
          const problem = problems[s.id];
          return (
            <li key={s.id} className="flex gap-2">
              <button type="button" onClick={() => onSeek(s)} title="Play this line"
                className="mt-1 h-9 shrink-0 rounded-lg px-2 font-mono text-xs text-slate-600 hover:bg-brand-50 hover:text-brand-700">
                {fmtTime(s.start)}
              </button>
              <div className="flex-1">
                <label className="sr-only" htmlFor={`seg-${s.id}`}>Line at {fmtTime(s.start)}</label>
                <textarea id={`seg-${s.id}`} rows={Math.max(1, Math.ceil(value.length / 60))} value={value}
                  onChange={(e) => {
                    const v = e.target.value;
                    const original = s.words.map((w) => w.w).join(" ");
                    setEdits((prev) => {
                      const next = { ...prev };
                      if (v === original) delete next[s.id];
                      else next[s.id] = v;
                      return next;
                    });
                  }}
                  className={`block w-full resize-y rounded-lg border px-2.5 py-1.5 text-base leading-snug focus:outline-none focus:ring-2 ${
                    problem ? "border-red-400 focus:ring-red-200" : edits[s.id] !== undefined ? "border-brand-400 bg-brand-50/40 focus:ring-brand-600/20" : "border-transparent hover:border-slate-200 focus:border-brand-600 focus:ring-brand-600/20"}`} />
                {problem && <p className="mt-1 text-sm text-red-700">{problem}</p>}
              </div>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}

// ---------------------------------------------------------------- clip picker

interface DraftClip { start: number; end: number; title: string; include: boolean; reason?: string }

function NumberBox({ label, value, onChange }: { label: string; value: number; onChange: (v: number) => void }) {
  return (
    <label className="flex flex-col text-xs font-medium text-slate-600">
      {label}
      <input type="number" step={0.1} min={0} value={Number(value.toFixed(2))}
        onChange={(e) => onChange(Math.max(0, Number(e.target.value)))}
        className="mt-1 w-24 rounded-lg border border-slate-300 px-2 py-1.5 text-base text-slate-900 focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/20" />
    </label>
  );
}

function ClipCard({ clip, index, duration, onChange, onPreview, onRemove }: {
  clip: DraftClip; index: number; duration: number; onChange: (c: DraftClip) => void; onPreview: () => void; onRemove: () => void;
}) {
  const len = clip.end - clip.start;
  const err = len < MIN_LEN || len > MAX_LEN ? `Must be ${MIN_LEN}-${MAX_LEN} s (now ${len.toFixed(1)} s)` : clip.end > duration + 0.5 ? "Ends after the video" : null;
  return (
    <div className={`rounded-2xl border p-4 transition-colors duration-200 ${clip.include ? "border-brand-300 bg-white" : "border-slate-200 bg-slate-50"}`}>
      <div className="flex items-start gap-3">
        <input type="checkbox" checked={clip.include} onChange={(e) => onChange({ ...clip, include: e.target.checked })}
          className="mt-2 h-5 w-5 shrink-0 accent-brand-600" aria-label={`Include clip ${index + 1}`} />
        <div className="min-w-0 flex-1 space-y-3">
          <label className="block">
            <span className="sr-only">Clip {index + 1} title</span>
            <input value={clip.title} maxLength={80} onChange={(e) => onChange({ ...clip, title: e.target.value })} placeholder={`Clip ${index + 1}`}
              className="w-full rounded-lg border border-transparent px-1 py-1 font-semibold text-slate-900 hover:border-slate-200 focus:border-brand-600 focus:outline-none" />
          </label>
          {clip.reason && <p className="text-sm text-slate-600">{clip.reason}</p>}
          <div className="flex flex-wrap items-end gap-3">
            <NumberBox label="Start (s)" value={clip.start} onChange={(v) => onChange({ ...clip, start: v })} />
            <NumberBox label="End (s)" value={clip.end} onChange={(v) => onChange({ ...clip, end: v })} />
            <span className={`pb-2 text-sm font-medium ${err ? "text-red-700" : "text-slate-700"}`}>{len.toFixed(1)} s</span>
          </div>
          {err && <p className="text-sm text-red-700">{err}</p>}
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" icon="play" onClick={onPreview}>Preview</Button>
            <Button variant="ghost" icon="trash" onClick={onRemove} aria-label={`Remove clip ${index + 1}`}>Remove</Button>
          </div>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- page

export function ClipJob({ id }: { id: number }) {
  const { refreshMe } = useSession();
  const player = useRef<RangePlayerHandle>(null);
  const { data: job, error: jobError } = usePolling(() => api<Job>(`/jobs/${id}`), (j) => active(j.status));
  const done = job?.status === "done";

  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [sugMeta, setSugMeta] = useState<Omit<Suggestions, "clips"> | null>(null);
  const [clips, setClips] = useState<DraftClip[]>([]);
  const [caption, setCaption] = useState<"original" | "roman">("original");
  const suggest = useAsync();
  const render = useAsync();

  const renders = usePolling(
    () => api<Job[]>("/jobs").then((js) => js.filter((j) => j.kind === "render" && j.parent_id === id)),
    (rs) => rs.some((r) => active(r.status)),
  );

  useEffect(() => {
    if (!done) return;
    refreshMe(); // the transcript charge just happened
    api<Transcript>(`/jobs/${id}/transcript`).then(setTranscript).catch(() => undefined);
    api<Suggestions>(`/jobs/${id}/suggestions`)
      .then((s) => applySuggestions(s))
      .catch((e) => { if (!(e instanceof ApiError && e.status === 404)) suggest.setError(e.message); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [done, id]);

  const applySuggestions = (s: Suggestions) => {
    const { clips: list, ...meta } = s;
    setSugMeta(meta);
    setClips(list.map((c) => ({ start: c.start, end: c.end, title: c.title, reason: c.reason, include: true })));
  };

  const runSuggest = async () => {
    const s = await suggest.run(() => api<Suggestions>(`/jobs/${id}/suggest`, { method: "POST" }));
    if (s) applySuggestions(s);
  };

  const duration = job?.duration ?? 0;
  const chosen = clips.filter((c) => c.include);
  const invalid = chosen.some((c) => c.end - c.start < MIN_LEN || c.end - c.start > MAX_LEN || c.end > duration + 0.5);

  const startRender = async () => {
    const r = await render.run(() => api<Job>(`/jobs/${id}/render`, {
      json: { clips: chosen.map(({ start, end, title }) => ({ start, end, title })), caption_script: caption },
    }));
    if (r) {
      await renders.refresh();
      document.getElementById("results")?.scrollIntoView({ behavior: "smooth" });
    }
  };

  const addClip = () => {
    const t = Math.floor(player.current?.currentTime() ?? 0);
    const end = Math.min(duration, t + 30);
    setClips([...clips, { start: Math.max(0, end - 30), end, title: "", include: chosen.length < 3 }]);
  };

  if (jobError) return <Alert>{jobError}</Alert>;
  if (!job) return <div className="flex justify-center py-20 text-slate-500"><Spinner className="h-6 w-6" /></div>;
  if (job.kind !== "transcribe") return <Alert>This job is not a video upload.</Alert>;

  return (
    <div>
      <PageTitle title={job.source_name || `Video ${id}`}
        subtitle={<span className="flex flex-wrap items-center gap-2">{fmtDuration(job.duration)} · {job.credits} credit{job.credits === 1 ? "" : "s"} <StatusBadge status={job.status} /></span>} />

      {active(job.status) && (
        <Card>
          <ProgressBar value={job.progress} label={job.status === "queued" ? "Waiting for the worker" : "Transcribing (Hindi speech to text, on our GPU)"} />
          <p className="mt-3 text-sm text-slate-600">You can leave this page. The job keeps running and shows up on your dashboard.</p>
        </Card>
      )}
      {job.status === "failed" && <Alert>{job.error || "Transcription failed."} No credits were used.</Alert>}

      {done && (
        // player alone in the left column so it can stay sticky without covering anything; work happens on the right
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
          <div className="lg:sticky lg:top-28">
            <RangePlayer ref={player} src={`/jobs/${id}/source`} />
            <p className="mt-2 text-sm text-slate-600">Click a time in the transcript or "Preview" on a clip to play just that part.</p>
          </div>
          <div className="space-y-6">
            <Card>
              <SectionTitle title="Clips" hint="Pick up to 3 moments of 20-60 s. Adjust the times, preview, then render."
                right={<Button onClick={runSuggest} loading={suggest.busy} icon="sparkles" variant={clips.length ? "secondary" : "primary"}>
                  {clips.length ? "Suggest again" : "Suggest clips"}
                </Button>} />
              {suggest.busy && <p className="mb-3 text-sm text-slate-600">The local AI is reading your transcript. This takes 10-60 seconds.</p>}
              {suggest.error && <div className="mb-3"><Alert>{suggest.error}</Alert></div>}
              {sugMeta && (
                <div className="mb-3 flex flex-wrap items-center gap-2 text-sm text-slate-600">
                  <Badge tone={sugMeta.method === "heuristic" ? "slate" : "brand"}>
                    {sugMeta.method === "llm" ? "Picked by AI" : sugMeta.method === "llm+heuristic" ? "AI + speech analysis" : "Speech analysis"}
                  </Badge>
                  {sugMeta.method === "heuristic" && sugMeta.llm_error && <span>The local AI was unavailable, so clips were picked from speech pace and hooks.</span>}
                  {sugMeta.note && <span>{sugMeta.note}</span>}
                </div>
              )}
              {clips.length === 0 && !suggest.busy && (
                <EmptyState icon="scissors" title="No clips yet">Click "Suggest clips", or add one at the player's current time.</EmptyState>
              )}
              <div className="space-y-3">
                {clips.map((c, i) => (
                  <ClipCard key={i} clip={c} index={i} duration={duration}
                    onChange={(nc) => setClips(clips.map((x, j) => (j === i ? nc : x)))}
                    onPreview={() => player.current?.play(c.start, c.end)}
                    onRemove={() => setClips(clips.filter((_, j) => j !== i))} />
                ))}
              </div>
              <Button variant="ghost" icon="plus" onClick={addClip} className="mt-3">Add clip at player position</Button>

              <div className="mt-6 space-y-3 border-t border-slate-200 pt-5">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-sm font-medium text-slate-800">Captions</span>
                  <Segmented label="Caption script" value={caption} onChange={setCaption}
                    options={[{ value: "original", label: "Original (Devanagari)" }, { value: "roman", label: "Roman Hinglish" }]} />
                </div>
                {chosen.length > 3 && <Alert kind="warning">Select at most 3 clips.</Alert>}
                {render.error && <Alert>{render.error}</Alert>}
                <Button onClick={startRender} loading={render.busy} disabled={chosen.length === 0 || chosen.length > 3 || invalid} icon="film" className="w-full sm:w-auto">
                  Render {chosen.length || ""} clip{chosen.length === 1 ? "" : "s"}
                </Button>
                <p className="text-sm text-slate-600">Rendering is included in the credits you already used for this video.</p>
              </div>
            </Card>
            {transcript ? (
              <TranscriptEditor jobId={id} transcript={transcript} onSaved={setTranscript}
                onSeek={(s) => player.current?.play(s.start, s.end)} />
            ) : (
              <Card><Spinner /></Card>
            )}
          </div>
        </div>
      )}

      {done && (
        <section id="results" className="mt-10">
          <h2 className="mb-4 text-xl">Rendered clips</h2>
          {renders.data && renders.data.length === 0 && <EmptyState icon="film" title="Nothing rendered yet">Your finished Shorts will appear here.</EmptyState>}
          <div className="space-y-6">
            {renders.data?.map((r) => (
              <Card key={r.id}>
                <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                  <p className="font-semibold">Render #{r.id}{r.result.caption_script ? ` · ${r.result.caption_script === "roman" ? "Roman" : "Devanagari"} captions` : ""}</p>
                  <StatusBadge status={r.status} />
                </div>
                {active(r.status) && <ProgressBar value={r.progress} label="Rendering 1080x1920 with captions" />}
                {r.status === "failed" && <Alert>{r.error}</Alert>}
                {r.status === "done" && (
                  <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
                    {r.result.clips?.map((c, i) => (
                      <ShortResult key={c.url} url={c.url} title={c.title || `Clip ${i + 1}`} size={c.size_bytes}
                        sub={`${fmtTime(c.start)}-${fmtTime(c.end)} · ${c.duration.toFixed(0)} s`} />
                    ))}
                  </div>
                )}
              </Card>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
