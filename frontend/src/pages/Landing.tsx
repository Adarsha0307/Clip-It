import { useEffect, useState } from "react";

import { Icon, type IconName } from "../components/icons";
import { LinkButton } from "../components/ui";
import { api, type PublicConfig } from "../lib/api";
import { useSession } from "../lib/session";

function Feature({ icon, title, children }: { icon: IconName; title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-6">
      <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-100 text-brand-700"><Icon name={icon} /></span>
      <h3 className="mt-4 text-lg">{title}</h3>
      <div className="mt-2 text-slate-600">{children}</div>
    </div>
  );
}

function Step({ n, children }: { n: number; children: React.ReactNode }) {
  return (
    <li className="flex gap-3">
      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-900 text-sm font-semibold text-white">{n}</span>
      <span className="text-slate-700">{children}</span>
    </li>
  );
}

function DemoSlot({ url }: { url?: string }) {
  return (
    <div className="mx-auto aspect-[9/16] w-full max-w-[280px] overflow-hidden rounded-3xl border-4 border-slate-900 bg-slate-900 shadow-xl">
      {url ? (
        <video src={url} className="h-full w-full object-cover" controls muted playsInline preload="metadata" aria-label="Demo Short made with Clip It" />
      ) : (
        <div className="flex h-full flex-col items-center justify-center gap-3 bg-gradient-to-b from-brand-600 to-accent-600 p-6 text-center text-white">
          <Icon name="play" className="h-10 w-10" fill="currentColor" />
          <p className="font-display text-lg">Demo video</p>
          <p className="text-sm text-white/90">"Doston, aaj main aapko <span className="rounded bg-yellow-300 px-1 text-slate-900">teen</span> tips batata hoon"</p>
        </div>
      )}
    </div>
  );
}

export function Landing() {
  const { loggedIn } = useSession();
  const [cfg, setCfg] = useState<PublicConfig | null>(null);
  useEffect(() => {
    api<PublicConfig>("/config/public").then(setCfg).catch(() => undefined);
  }, []);

  return (
    <div className="space-y-20">
      {/* hero */}
      <section className="grid items-center gap-10 md:grid-cols-[1.2fr_1fr]">
        <div>
          <p className="inline-flex items-center gap-2 rounded-full bg-brand-50 px-3 py-1 text-sm font-semibold text-brand-800">
            <Icon name="sparkles" className="h-4 w-4" /> Built for Hindi and Hinglish creators
          </p>
          <h1 className="mt-4 text-4xl leading-tight sm:text-5xl">Long video in. Viral-ready Shorts out.</h1>
          <p className="mt-4 max-w-xl text-lg text-slate-600">
            Upload a Hindi or Hinglish video and get three vertical clips with word-by-word captions, in Devanagari or
            Roman Hinglish. Or type a topic and create a brand new Short with an AI-written script.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            {loggedIn ? (
              <LinkButton href="#/dashboard" icon="play">Open your dashboard</LinkButton>
            ) : (
              <>
                <LinkButton href="#/signup">Sign up with an invite code</LinkButton>
                {cfg?.invite_request_url && (
                  <LinkButton href={cfg.invite_request_url} variant="secondary">Request an invite</LinkButton>
                )}
              </>
            )}
          </div>
          {cfg && !loggedIn && <p className="mt-3 text-sm text-slate-600">{cfg.signup_credits} free credits when you join. No card needed.</p>}
        </div>
        <DemoSlot url={cfg?.demo_video_url} />
      </section>

      {/* features */}
      <section aria-labelledby="how">
        <h2 id="how" className="text-2xl sm:text-3xl">Two ways to make Shorts</h2>
        <div className="mt-6 grid gap-5 md:grid-cols-2">
          <Feature icon="scissors" title="Clip: from your long video">
            <ol className="mt-2 space-y-3">
              <Step n={1}>Upload a video up to {cfg?.max_video_minutes ?? 60} minutes.</Step>
              <Step n={2}>Fix the transcript if anything was misheard.</Step>
              <Step n={3}>Pick or adjust the 3 clips our AI suggests.</Step>
              <Step n={4}>Download 1080x1920 clips with burned-in captions.</Step>
            </ol>
          </Feature>
          <Feature icon="wand" title="Create: from just a topic">
            <ol className="mt-2 space-y-3">
              <Step n={1}>Type a topic. Get a Hinglish script with a 3-second hook.</Step>
              <Step n={2}>Record your voice in the browser (or use an AI voice).</Step>
              <Step n={3}>Add your own footage or screen recordings.</Step>
              <Step n={4}>Get a captioned vertical Short, ready to post.</Step>
            </ol>
          </Feature>
        </div>
      </section>

      {/* pricing */}
      <section aria-labelledby="pricing">
        <h2 id="pricing" className="text-2xl sm:text-3xl">Simple credit pricing</h2>
        <p className="mt-2 text-slate-600">
          Clip costs {cfg?.clip_credits_per_minute ?? 1} credit per minute of source video. Create costs {cfg?.create_credits_per_short ?? 5} credits
          per rendered Short. Credits are only used when a job succeeds.
        </p>
        <div className="mt-6 grid gap-5 sm:grid-cols-3">
          <div className="rounded-2xl border border-slate-200 bg-white p-6">
            <p className="font-semibold text-slate-700">Starter</p>
            <p className="mt-2 font-display text-3xl">Free</p>
            <p className="mt-1 text-slate-600">{cfg?.signup_credits ?? 30} credits on signup</p>
          </div>
          {(cfg?.packs ?? [{ id: "small", credits: 100, price_inr: 199 }, { id: "large", credits: 300, price_inr: 499 }]).map((p, i) => (
            <div key={p.id} className={`rounded-2xl border bg-white p-6 ${i === 1 ? "border-brand-600 ring-2 ring-brand-600/20" : "border-slate-200"}`}>
              <p className="flex items-center justify-between font-semibold text-slate-700">
                {p.credits} credits {i === 1 && <span className="rounded-full bg-brand-100 px-2 py-0.5 text-xs text-brand-800">Best value</span>}
              </p>
              <p className="mt-2 font-display text-3xl">Rs {p.price_inr}</p>
              <p className="mt-1 text-slate-600">Rs {(p.price_inr / p.credits).toFixed(2)} per credit</p>
            </div>
          ))}
        </div>
      </section>

      {/* privacy */}
      <section aria-labelledby="privacy" className="rounded-3xl bg-slate-900 p-8 text-white sm:p-10">
        <h2 id="privacy" className="text-2xl text-white sm:text-3xl">Your videos stay yours</h2>
        <div className="mt-6 grid gap-6 sm:grid-cols-3">
          {([
            ["clock", "Deleted after 48 hours", `Uploads and results are removed ${cfg?.retention_hours ?? 48} hours after processing.`],
            ["cpu", "AI runs on our own machine", "Transcription, scripts and captions run locally. Your audio is never sent to a cloud AI."],
            ["ban", "We never post for you", "No YouTube login, no channel access. You download and post yourself."],
          ] as [IconName, string, string][]).map(([icon, t, d]) => (
            <div key={t}>
              <Icon name={icon} className="h-6 w-6 text-brand-200" />
              <p className="mt-3 font-semibold">{t}</p>
              <p className="mt-1 text-sm text-slate-300">{d}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
