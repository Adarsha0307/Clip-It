import { useState, type FormEvent } from "react";

import { PageTitle } from "../components/Layout";
import { Alert, Button, Card, Input, Select } from "../components/ui";
import { api, type Project } from "../lib/api";
import { navigate, useAsync } from "../lib/hooks";

const TONES = ["informative", "funny", "motivational", "storytelling", "dramatic", "casual"] as const;
const IDEAS = ["chai peene ke fayde", "college mein paise kaise bachaye", "phone ki battery lambi kaise chalaye", "interview mein confidence kaise laye"];

export function CreateNew() {
  const [topic, setTopic] = useState("");
  const [tone, setTone] = useState<(typeof TONES)[number]>("casual");
  const [length, setLength] = useState(45);
  const { busy, error, run } = useAsync();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const p = await run(() => api<Project>("/create/script", { json: { topic, tone, length_seconds: length } }));
    if (p) navigate(`/create/${p.project.id}`);
  };

  return (
    <div className="mx-auto max-w-2xl">
      <PageTitle title="Create a Short" subtitle="Start with a topic. Our local AI writes a Hinglish script with a hook in the first 3 seconds." />
      <Card>
        <form onSubmit={submit} className="space-y-5">
          <Input label="Topic" required minLength={3} maxLength={200} value={topic} onChange={(e) => setTopic(e.target.value)}
                 placeholder="e.g. subah jaldi uthne ke 3 tarike" />
          <div className="flex flex-wrap gap-2" aria-label="Topic ideas">
            {IDEAS.map((i) => (
              <button key={i} type="button" onClick={() => setTopic(i)}
                className="rounded-full border border-slate-300 px-3 py-1.5 text-sm text-slate-700 hover:border-brand-500 hover:bg-brand-50">
                {i}
              </button>
            ))}
          </div>
          <div className="grid gap-5 sm:grid-cols-2">
            <Select label="Tone" value={tone} onChange={(e) => setTone(e.target.value as (typeof TONES)[number])}>
              {TONES.map((t) => <option key={t} value={t}>{t[0].toUpperCase() + t.slice(1)}</option>)}
            </Select>
            <div className="space-y-1.5">
              <label htmlFor="len" className="block text-sm font-medium text-slate-800">Length: {length} seconds</label>
              <input id="len" type="range" min={30} max={60} step={5} value={length} onChange={(e) => setLength(Number(e.target.value))}
                     className="h-11 w-full accent-brand-600" />
              <p className="text-sm text-slate-600">Up to {Math.round((150 * length) / 60)} words.</p>
            </div>
          </div>
          {busy && <Alert kind="info">Writing your script on our machine. This usually takes 10-30 seconds.</Alert>}
          {error && <Alert>{error}</Alert>}
          <Button type="submit" loading={busy} icon="sparkles" className="w-full sm:w-auto">Write my script</Button>
          <p className="text-sm text-slate-600">Scripts are free. A rendered Short costs 5 credits.</p>
        </form>
      </Card>
    </div>
  );
}
