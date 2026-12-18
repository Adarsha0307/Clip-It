import { useEffect, useState, type ReactNode } from "react";

import { ArrowPill } from "../components/Layout";
import { Icon, type IconName } from "../components/icons";
import { LinkButton } from "../components/ui";
import { api, type PublicConfig } from "../lib/api";
import { useSession } from "../lib/session";

/* Caption chunks exactly like the render engine makes them: max 4 words, active word yellow. */
const DEMO_CHUNKS = [["Doston,", "aaj", "main", "aapko"], ["teen", "tips", "batata", "hoon"], ["jo", "aapki", "life", "badal"], ["denge!"]];

function useCaptionTicker(total: number, ms = 420) {
  const [i, setI] = useState(0);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const t = window.setInterval(() => setI((n) => (n + 1) % total), ms);
    return () => window.clearInterval(t);
  }, [total, ms]);
  return i;
}

/** Phone mock-up playing a Short: the demo video if the owner set one, else a live caption preview. */
function PhoneShort({ url }: { url?: string }) {
  const flat = DEMO_CHUNKS.flat();
  const tick = useCaptionTicker(flat.length);
  let chunk = 0, seen = 0;
  while (seen + DEMO_CHUNKS[chunk].length <= tick) seen += DEMO_CHUNKS[chunk++].length;
  const active = tick - seen;

  return (
    <div className="animate-float relative mx-auto w-[230px] sm:w-[260px]" style={{ ["--tilt" as string]: "-4deg" }}>
      <div aria-hidden="true" className="glow inset-6 bg-brand-500/50" />
      <div className="relative aspect-[9/16] overflow-hidden rounded-[2.2rem] border border-white/15 bg-black p-1.5 shadow-2xl shadow-black/60">
        <div className="relative h-full w-full overflow-hidden rounded-[1.8rem]">
          {url ? (
            <video src={url} className="h-full w-full object-cover" controls muted playsInline preload="metadata" aria-label="Demo Short made with Clip It" />
          ) : (
            <div className="flex h-full flex-col bg-[radial-gradient(120%_80%_at_20%_10%,#ec4899_0%,#7c1d4f_45%,#140a10_100%)] p-5 text-left text-white"
                 role="img" aria-label="Example Short: a headline with word-by-word captions">
              <span className="self-start rounded-full bg-black/40 px-2.5 py-1 text-[11px] font-semibold tracking-wide text-white/90">TIP 3 OF 3</span>
              <p className="mt-6 font-display text-[1.65rem] leading-[1.15]">
                Subah ki<br /><span className="whitespace-nowrap rounded-md bg-caption px-1.5 text-zinc-950">3 aadatein</span>
              </p>
              <div className="caption-text mt-auto pb-10 text-center font-display text-xl leading-snug" aria-hidden="true">
                {DEMO_CHUNKS[chunk].map((w, k) => (
                  <span key={k} style={k === active ? { color: "var(--color-caption)" } : undefined}>{w} </span>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function Chip({ icon, children, className }: { icon: IconName; children: ReactNode; className: string }) {
  return (
    <span className={`absolute z-10 hidden items-center gap-1.5 rounded-full border border-white/10 bg-surface/90 px-3 py-1.5 text-xs font-semibold text-zinc-200 shadow-lg backdrop-blur md:inline-flex ${className}`}>
      <Icon name={icon} className="h-3.5 w-3.5 text-brand-400" />{children}
    </span>
  );
}

function Eyebrow({ children }: { children: ReactNode }) {
  return <p className="text-xs font-bold uppercase tracking-[0.25em] text-brand-400">{children}</p>;
}

function ModeCard({ icon, tag, title, steps }: { icon: IconName; tag: string; title: string; steps: ReactNode[] }) {
  return (
    <div className="gradient-border group relative overflow-hidden rounded-3xl p-7 transition duration-300 hover:-translate-y-1">
      <div aria-hidden="true" className="glow -right-20 -top-20 h-48 w-48 bg-brand-500/0 transition duration-500 group-hover:bg-brand-500/20" />
      <div className="flex items-center gap-3">
        <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-brand-gradient text-white"><Icon name={icon} /></span>
        <span className="rounded-full border border-line-strong px-3 py-1 text-xs font-bold uppercase tracking-widest text-muted">{tag}</span>
      </div>
      <h3 className="mt-5 text-2xl">{title}</h3>
      <ol className="mt-5 space-y-4">
        {steps.map((s, i) => (
          <li key={i} className="flex gap-3">
            <span className="text-brand-gradient w-7 shrink-0 font-display text-lg leading-6">{String(i + 1).padStart(2, "0")}</span>
            <span className="text-zinc-300">{s}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}

export function Landing() {
  const { loggedIn } = useSession();
  const [cfg, setCfg] = useState<PublicConfig | null>(null);
  useEffect(() => {
    api<PublicConfig>("/config/public").then(setCfg).catch(() => undefined);
  }, []);

  const facts: [string, string][] = [
    ["100%", "AI on our own machine"],
    ["1080x1920", "vertical, ready to post"],
    ["2", "caption scripts: Devanagari & Roman"],
    [`${cfg?.retention_hours ?? 48} h`, "then your files are deleted"],
  ];

  return (
    <div className="space-y-28 pb-10">
      {/* hero */}
      <section className="relative pt-4 text-center sm:pt-8">
        <div aria-hidden="true" className="glow left-1/2 top-24 h-72 w-[38rem] max-w-full -translate-x-1/2 bg-accent-500/15" />
        <p className="relative inline-flex items-center gap-2 rounded-full border border-white/10 bg-surface/80 px-4 py-1.5 text-sm font-semibold text-zinc-200">
          <Icon name="sparkles" className="h-4 w-4 text-brand-400" /> Built for Hindi and Hinglish creators
        </p>
        <h1 className="relative mt-8">
          <img src="/brand/clipit-wordmark.svg" alt="Clip It!" width={1030} height={252} className="mx-auto w-full max-w-4xl drop-shadow-[0_10px_40px_rgba(236,72,153,0.25)]" />
          <span className="mt-6 block text-2xl text-fg sm:text-4xl">Long video in. <span className="text-brand-gradient">Viral-ready Shorts out.</span></span>
        </h1>
        <p className="relative mx-auto mt-5 max-w-2xl text-lg text-muted">
          Upload a Hindi or Hinglish video and get three vertical clips with word-by-word captions. Or paste a script and
          get a finished Short with voice, graphics and captions in one click.
        </p>
        <div className="relative mt-9 flex flex-wrap items-center justify-center gap-3">
          {loggedIn ? (
            <ArrowPill href="#/dashboard" size="lg">Open your dashboard</ArrowPill>
          ) : (
            <>
              <ArrowPill href="#/signup" size="lg">{cfg?.invite_required ? "Sign up with an invite code" : "Sign up free"}</ArrowPill>
              {cfg?.invite_required && cfg.invite_request_url && <LinkButton href={cfg.invite_request_url} variant="secondary" className="min-h-13">Request an invite</LinkButton>}
            </>
          )}
        </div>
        {cfg && !loggedIn && <p className="relative mt-4 text-sm text-subtle">{cfg.signup_credits} free credits when you join. No card needed.</p>}

        <div className="relative mx-auto mt-16 max-w-xl">
          <Chip icon="captions" className="left-0 top-16 -rotate-3">Word-by-word captions</Chip>
          <Chip icon="type" className="right-0 top-36 rotate-2">देवनागरी or Roman</Chip>
          <Chip icon="mic" className="bottom-28 left-4 rotate-2">AI voice or your own</Chip>
          <Chip icon="phone" className="bottom-12 right-6 -rotate-2">1080x1920 MP4</Chip>
          <PhoneShort url={cfg?.demo_video_url} />
        </div>
      </section>

      {/* honest facts strip (in place of partner logos) */}
      <section aria-label="Clip It in numbers" className="grid grid-cols-2 gap-px overflow-hidden rounded-3xl border border-line bg-line sm:grid-cols-4">
        {facts.map(([n, t]) => (
          <div key={t} className="bg-base px-5 py-6 text-center">
            <p className="font-display text-2xl text-fg sm:text-3xl">{n}</p>
            <p className="mt-1 text-sm text-muted">{t}</p>
          </div>
        ))}
      </section>

      {/* modes */}
      <section aria-labelledby="how">
        <div className="text-center">
          <Eyebrow>Two studios</Eyebrow>
          <h2 id="how" className="mt-3 text-3xl sm:text-5xl">Two ways to make Shorts</h2>
        </div>
        <div className="mt-10 grid gap-6 md:grid-cols-2">
          <ModeCard icon="scissors" tag="Clip" title="From your long video" steps={[
            `Upload a video up to ${cfg?.max_video_minutes ?? 60} minutes.`,
            "Fix the transcript if anything was misheard.",
            "Pick or adjust the 3 clips our AI suggests.",
            "Download 1080x1920 clips with burned-in captions.",
          ]} />
          <ModeCard icon="wand" tag="Create" title="From just a script" steps={[
            "Paste your script, or type a topic and get a Hinglish script with a 3-second hook.",
            "AI voice, title graphics and captions are made automatically.",
            "Edit anything: script, voice, caption words, your own clips.",
            "Download a captioned vertical Short, ready to post.",
          ]} />
        </div>
      </section>

      {/* pricing */}
      <section aria-labelledby="pricing">
        <div className="text-center">
          <Eyebrow>Credits</Eyebrow>
          <h2 id="pricing" className="mt-3 text-3xl sm:text-5xl">Simple credit pricing</h2>
          <p className="mx-auto mt-4 max-w-2xl text-muted">
            Clip costs {cfg?.clip_credits_per_minute ?? 1} credit per minute of source video. Create costs {cfg?.create_credits_per_short ?? 5} credits
            per rendered Short. Credits are only used when a job succeeds.
          </p>
        </div>
        <div className="mt-10 grid gap-5 sm:grid-cols-3">
          <div className="rounded-3xl border border-line bg-surface p-7">
            <p className="font-semibold text-zinc-300">Starter</p>
            <p className="mt-3 font-display text-4xl">Free</p>
            <p className="mt-1 text-muted">{cfg?.signup_credits ?? 30} credits on signup</p>
          </div>
          {(cfg?.packs ?? [{ id: "small", credits: 100, price_inr: 199 }, { id: "large", credits: 300, price_inr: 499 }]).map((p, i) => (
            <div key={p.id} className={`rounded-3xl p-7 ${i === 1 ? "gradient-border shadow-xl shadow-brand-500/10" : "border border-line bg-surface"}`}>
              <p className="flex items-center justify-between font-semibold text-zinc-300">
                {p.credits} credits {i === 1 && <span className="rounded-full bg-brand-gradient px-2.5 py-0.5 text-xs text-white">Best value</span>}
              </p>
              <p className="mt-3 font-display text-4xl">Rs {p.price_inr}</p>
              <p className="mt-1 text-muted">Rs {(p.price_inr / p.credits).toFixed(2)} per credit</p>
            </div>
          ))}
        </div>
      </section>

      {/* privacy */}
      <section aria-labelledby="privacy" className="relative overflow-hidden rounded-[2rem] border border-line bg-surface p-8 sm:p-12">
        <div aria-hidden="true" className="glow -bottom-32 -right-24 h-80 w-80 bg-accent-500/25" />
        <div aria-hidden="true" className="glow -left-24 -top-32 h-72 w-72 bg-brand-500/20" />
        <div className="relative">
          <Eyebrow>Privacy</Eyebrow>
          <h2 id="privacy" className="mt-3 text-3xl sm:text-4xl">Your videos stay yours</h2>
          <div className="mt-8 grid gap-8 sm:grid-cols-3">
            {([
              ["clock", "Deleted after 48 hours", `Uploads and results are removed ${cfg?.retention_hours ?? 48} hours after processing.`],
              ["cpu", "AI runs on our own machine", "Transcription, scripts and captions run locally. Your audio is never sent to a cloud AI."],
              ["ban", "We never post for you", "No YouTube login, no channel access. You download and post yourself."],
            ] as [IconName, string, string][]).map(([icon, t, d]) => (
              <div key={t}>
                <span className="flex h-11 w-11 items-center justify-center rounded-2xl border border-white/10 bg-raised text-brand-400"><Icon name={icon} /></span>
                <p className="mt-4 font-semibold text-fg">{t}</p>
                <p className="mt-1 text-sm text-muted">{d}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* closing call to action */}
      {!loggedIn && (
        <section className="text-center">
          <h2 className="text-3xl sm:text-5xl">Your next Short is <span className="text-brand-gradient">one upload away.</span></h2>
          <div className="mt-8 flex justify-center"><ArrowPill href="#/signup" size="lg">Get started free</ArrowPill></div>
        </section>
      )}
    </div>
  );
}
