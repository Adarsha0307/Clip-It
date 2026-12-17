import { useMemo, useState, type ReactNode } from "react";

import { api, type Segment, type Transcript } from "../lib/api";
import { fmtTime, useAsync } from "../lib/hooks";
import { Icon } from "./icons";
import { Alert, Button, Card, SectionTitle } from "./ui";

/** Fix mis-heard words line by line. Each line must keep its word count, so every word keeps its timestamp
 * (same rule as the server). Used for CLIP transcripts and CREATE captions. */
export function TranscriptEditor({ endpoint, transcript, onSaved, onSeek, title = "Transcript", step, savedNote,
  hint = "Fix misheard words. Each line keeps its number of words so every caption stays on time." }: {
  endpoint: string; transcript: Transcript; onSaved: (t: Transcript) => void; onSeek?: (s: Segment) => void;
  title?: string; hint?: ReactNode; step?: number; savedNote?: ReactNode;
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
    const t = await run(() => api<Transcript>(endpoint, { method: "PATCH", json: { segments } }));
    if (t) {
      setEdits({});
      onSaved(t);
      setSaved(true);
    }
  };

  return (
    <Card>
      <SectionTitle step={step} title={title} hint={hint}
        right={
          <div className="flex items-center gap-2">
            {saved && !dirty && <span className="flex items-center gap-1 text-sm text-emerald-400"><Icon name="check" className="h-4 w-4" />Saved</span>}
            <Button onClick={save} disabled={!dirty || Object.keys(problems).length > 0} loading={busy} variant="secondary">Save changes</Button>
          </div>
        } />
      {saved && !dirty && savedNote && <div className="mb-3"><Alert kind="success">{savedNote}</Alert></div>}
      {error && <div className="mb-3"><Alert>{error}</Alert></div>}
      <ol className="max-h-[32rem] space-y-2 overflow-y-auto pr-1">
        {transcript.segments.map((s) => {
          const value = edits[s.id] ?? s.words.map((w) => w.w).join(" ");
          const problem = problems[s.id];
          return (
            <li key={s.id} className="flex gap-2">
              <button type="button" onClick={() => onSeek?.(s)} title={onSeek ? "Play this line" : undefined} disabled={!onSeek}
                className="mt-1 h-9 shrink-0 rounded-lg px-2 font-mono text-xs text-muted hover:bg-brand-500/10 hover:text-brand-300 disabled:hover:bg-transparent">
                {fmtTime(s.start)}
              </button>
              <div className="flex-1">
                <label className="sr-only" htmlFor={`seg-${s.id}`}>Line at {fmtTime(s.start)}</label>
                <textarea id={`seg-${s.id}`} rows={Math.max(1, Math.ceil(value.length / 60))} value={value}
                  onChange={(e) => {
                    const v = e.target.value;
                    const original = s.words.map((w) => w.w).join(" ");
                    setSaved(false);
                    setEdits((prev) => {
                      const next = { ...prev };
                      if (v === original) delete next[s.id];
                      else next[s.id] = v;
                      return next;
                    });
                  }}
                  className={`block w-full resize-y rounded-lg border px-2.5 py-1.5 text-base leading-snug focus:outline-none focus:ring-2 ${
                    problem ? "border-red-500/60 focus:ring-red-500/30" : edits[s.id] !== undefined ? "border-brand-500/60 bg-brand-500/5 focus:ring-brand-500/25" : "border-transparent hover:border-line focus:border-brand-500 focus:ring-brand-500/25"}`} />
                {problem && <p className="mt-1 text-sm text-red-400">{problem}</p>}
              </div>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}
