import { useEffect, useRef } from "react";

import { Icon } from "../components/icons";
import { PageTitle } from "../components/Layout";
import { Alert, Badge, Card, EmptyState, LinkButton, Spinner, StatusBadge } from "../components/ui";
import { api, type Job } from "../lib/api";
import { active, fmtDate, fmtDuration, usePolling } from "../lib/hooks";
import { useSession } from "../lib/session";

const kindLabel: Record<Job["kind"], string> = {
  transcribe: "Transcribe",
  render: "Render clips",
  create_script: "Script",
  create_voice: "Voice",
  create_render: "Render Short",
  create_auto: "Auto Short",
};

/** Where a job's page is: CLIP jobs open their source job, CREATE jobs their project. */
function jobHref(j: Job): string {
  if (j.kind === "transcribe") return `#/clip/${j.id}`;
  if (j.kind === "render") return `#/clip/${j.parent_id}`;
  if (j.kind === "create_script") return `#/create/${j.id}`;
  return `#/create/${j.parent_id}`;
}

export function Dashboard() {
  const { me, refreshMe } = useSession();
  const { data: jobs, error } = usePolling(() => api<Job[]>("/jobs"), (js) => js.some((j) => active(j.status)), 3000);

  // a job finishing changes the balance: refresh the credit pill when the number of active jobs drops
  const activeCount = jobs?.filter((j) => active(j.status)).length ?? 0;
  const prev = useRef(activeCount);
  useEffect(() => {
    if (activeCount < prev.current) refreshMe();
    prev.current = activeCount;
  }, [activeCount, refreshMe]);

  return (
    <div>
      <PageTitle title="Dashboard" subtitle={me?.email} />
      <div className="grid gap-5 md:grid-cols-3">
        <Card>
          <p className="flex items-center gap-2 text-sm font-semibold text-slate-600"><Icon name="coins" className="h-4 w-4" /> Credits</p>
          <p className="mt-2 font-display text-4xl">{me?.credits_available ?? "–"}</p>
          <p className="mt-1 text-sm text-slate-600">
            available{me && me.credits !== me.credits_available ? ` (${me.credits - me.credits_available} reserved by running jobs)` : ""}
          </p>
          <p className="mt-3 text-sm text-slate-600">Clip: 1 credit per source minute. Create: 5 per Short.</p>
        </Card>
        <Card className="flex flex-col justify-between">
          <div>
            <p className="flex items-center gap-2 font-semibold"><Icon name="scissors" className="h-5 w-5 text-brand-600" /> Clip a long video</p>
            <p className="mt-1 text-sm text-slate-600">Upload, fix the transcript, get 3 captioned Shorts.</p>
          </div>
          <LinkButton href="#/clip" className="mt-4" icon="upload">Upload video</LinkButton>
        </Card>
        <Card className="flex flex-col justify-between">
          <div>
            <p className="flex items-center gap-2 font-semibold"><Icon name="wand" className="h-5 w-5 text-brand-600" /> Create from a topic</p>
            <p className="mt-1 text-sm text-slate-600">AI script, your voice, your footage.</p>
          </div>
          <LinkButton href="#/create" className="mt-4" variant="accent" icon="sparkles">New Short</LinkButton>
        </Card>
      </div>

      <h2 className="mb-3 mt-10 text-xl">Your jobs</h2>
      {error && <Alert>{error}</Alert>}
      {!jobs && !error && <div className="flex justify-center py-10 text-slate-500"><Spinner className="h-6 w-6" /></div>}
      {jobs && jobs.length === 0 && (
        <EmptyState icon="film" title="No jobs yet">Upload a video or create a Short to get started.</EmptyState>
      )}
      {jobs && jobs.length > 0 && (
        <ul className="divide-y divide-slate-200 overflow-hidden rounded-2xl border border-slate-200 bg-white">
          {jobs.map((j) => (
            <li key={j.id}>
              <a href={jobHref(j)} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 transition-colors duration-200 hover:bg-slate-50">
                <Badge tone={j.mode === "clip" ? "brand" : "accent"}>{j.mode === "clip" ? "Clip" : "Create"}</Badge>
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium text-slate-900">{j.source_name || `Job ${j.id}`}</p>
                  <p className="text-sm text-slate-600">
                    {kindLabel[j.kind]}
                    {j.duration ? ` · ${fmtDuration(j.duration)}` : ""}
                    {j.credits ? ` · ${j.credits} credit${j.credits > 1 ? "s" : ""}` : ""}
                    {` · ${fmtDate(j.created_at)}`}
                  </p>
                  {j.status === "failed" && j.error && <p className="mt-0.5 text-sm text-red-700">{j.error}</p>}
                </div>
                <div className="flex items-center gap-2">
                  {j.status === "running" && <span className="text-sm text-slate-600">{Math.round(j.progress)}%</span>}
                  <StatusBadge status={j.status} />
                </div>
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
