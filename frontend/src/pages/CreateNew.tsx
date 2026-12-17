import { useState, type FormEvent } from "react";

import { PageTitle } from "../components/Layout";
import { Alert, Button, Card, Segmented, Select } from "../components/ui";
import { api, type Project } from "../lib/api";
import { navigate, useAsync } from "../lib/hooks";
import { useSession } from "../lib/session";

const TONES = ["informative", "funny", "motivational", "storytelling", "dramatic", "casual"] as const;
const SCRIPT_MIN_WORDS = 12; // same rule as the server: fewer words = a topic for the AI to write about
const VOICES = [{ value: "hf_alpha", label: "Female voice" }, { value: "hm_omega", label: "Male voice" }] as const;
type Voice = (typeof VOICES)[number]["value"];

const EXAMPLE = `Salary aate hi gayab? Yeh 50-30-20 rule aapko bacha lega.
Salary ka 50 percent zaroorat pe: rent, khana, bills.
30 percent apne shauk pe: shopping, movies, bahar khana.
Aur 20 percent seedha savings mein, salary aate hi.
Aise money hacks ke liye abhi follow karo!`;

export function CreateNew() {
  const { me, refreshMe } = useSession();
  const [text, setText] = useState("");
  const [tone, setTone] = useState<(typeof TONES)[number]>("casual");
  const [length, setLength] = useState(45);
  const [voice, setVoice] = useState<Voice>("hf_alpha");
  const { busy, error, run } = useAsync();

  const words = text.split(/\s+/).filter(Boolean).length;
  const isScript = words >= SCRIPT_MIN_WORDS;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const body = isScript ? { script: text, auto: true, voice } : { topic: text, tone, length_seconds: length, auto: true, voice };
    const p = await run(() => api<Project & { auto_error?: string }>("/create/script", { json: body }));
    if (p) {
      if (p.auto_error) sessionStorage.setItem(`auto_error_${p.project.id}`, p.auto_error);
      await refreshMe();
      navigate(`/create/${p.project.id}`);
    }
  };

  return (
    <div className="mx-auto max-w-2xl">
      <PageTitle title="Create a Short" subtitle="Paste your script. We add the voice, the graphics and the captions, then you can edit anything." />
      <Card>
        <form onSubmit={submit} className="space-y-5">
          <div className="space-y-1.5">
            <div className="flex items-end justify-between gap-2">
              <label htmlFor="script" className="text-sm font-medium text-slate-800">Your script</label>
              <button type="button" onClick={() => setText(EXAMPLE)} className="text-sm font-medium text-brand-700 underline">Use an example</button>
            </div>
            <textarea id="script" rows={9} value={text} onChange={(e) => setText(e.target.value)} maxLength={3000}
              placeholder={"Paste your script here, one line per sentence.\nOr just type a topic (e.g. \"subah jaldi uthne ke 3 tarike\") and AI will write the script."}
              className="block w-full rounded-xl border border-slate-300 px-3 py-2.5 text-base leading-relaxed focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/20" />
            <p className="text-sm text-slate-600">
              {words === 0 ? "First line = the hook, last line = the call to action." :
                isScript ? `Script: ${words} words, about ${Math.max(30, Math.min(60, Math.round(words / 2.5)))} seconds${words > 150 ? " (too long: 150 words max)" : ""}.` :
                  "That looks like a topic: AI will write the script for you."}
            </p>
          </div>

          {!isScript && words > 0 && (
            <div className="grid gap-5 sm:grid-cols-2">
              <Select label="Tone" value={tone} onChange={(e) => setTone(e.target.value as (typeof TONES)[number])}>
                {TONES.map((t) => <option key={t} value={t}>{t[0].toUpperCase() + t.slice(1)}</option>)}
              </Select>
              <div className="space-y-1.5">
                <label htmlFor="len" className="block text-sm font-medium text-slate-800">Length: {length} seconds</label>
                <input id="len" type="range" min={30} max={60} step={5} value={length} onChange={(e) => setLength(Number(e.target.value))}
                       className="h-11 w-full accent-brand-600" />
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-3">
            <span className="text-sm font-medium text-slate-800">Voice</span>
            <Segmented label="Voice" value={voice} onChange={setVoice} options={VOICES.map((v) => ({ ...v }))} />
          </div>

          {busy && <Alert kind="info">{isScript ? "Setting up your Short..." : "Writing your script on our machine (10-30 seconds)..."}</Alert>}
          {error && <Alert>{error}</Alert>}
          <Button type="submit" loading={busy} disabled={words === 0 || words > 150} icon="sparkles" className="w-full sm:w-auto">
            Create my Short (5 credits, you have {me?.credits_available ?? "–"})
          </Button>
          <p className="text-sm text-slate-600">
            The AI voice is understandable but can sound robotic. After the video is made you can record your own voice,
            add your own clips or edit the script, then update the video.
          </p>
        </form>
      </Card>
    </div>
  );
}
