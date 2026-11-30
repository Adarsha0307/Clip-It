import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Icon } from "../components/icons";
import { PageTitle } from "../components/Layout";
import { Alert, Badge, Button, Card, EmptyState, SectionTitle, Segmented, Spinner, StatusBadge } from "../components/ui";
import { api, type JobStatus } from "../lib/api";
import { fmtDate, fmtDuration, useAsync } from "../lib/hooks";
import { useSession } from "../lib/session";

// ---------------------------------------------------------------- types (backend /admin/*)

interface Stats {
  users: number;
  jobs_by_status: Partial<Record<JobStatus, number>>;
  jobs_by_kind: Record<string, number>;
  credits: { granted_signup: number; granted_admin: number; purchased: number; spent: number; outstanding: number };
  invites: { unused: number; used: number };
}
interface AdminUser {
  id: number; email: string; is_admin: boolean; created_at: string; credits: number; credits_available: number;
  jobs: number; active_jobs: number | null; last_job_at: string | null;
}
interface LedgerEntry { id: number; delta: number; reason: string; job_id: number | null; note: string | null; created_at: string }
interface AdminJob {
  id: number; user_id: number; email: string; mode: string; kind: string; status: JobStatus; progress: number;
  error: string | null; source_name: string | null; duration: number | null; credits: number | null; created_at: string;
}
interface Invite { code: string; created_at: string; used_at: string | null; used_by_email: string | null; created_by_email: string | null }

function Stat({ label, value, sub }: { label: string; value: number | string; sub?: string }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4">
      <p className="text-sm text-slate-600">{label}</p>
      <p className="mt-1 font-display text-2xl">{value}</p>
      {sub && <p className="text-xs text-slate-500">{sub}</p>}
    </div>
  );
}

// ---------------------------------------------------------------- invites

function Invites({ onChange }: { onChange: () => void }) {
  const [list, setList] = useState<Invite[] | null>(null);
  const [count, setCount] = useState(3);
  const [fresh, setFresh] = useState<string[]>([]);
  const [copied, setCopied] = useState<string | null>(null);
  const { busy, error, run } = useAsync();

  const load = useCallback(() => api<Invite[]>("/admin/invites").then(setList), []);
  useEffect(() => { load(); }, [load]);

  const create = async (e: FormEvent) => {
    e.preventDefault();
    const r = await run(() => api<{ codes: string[] }>("/admin/invites", { json: { count } }));
    if (r) { setFresh(r.codes); await load(); onChange(); }
  };
  const revoke = async (code: string) => {
    if (!window.confirm(`Revoke invite code ${code}? It will stop working.`)) return;
    await run(() => api(`/admin/invites/${encodeURIComponent(code)}`, { method: "DELETE" }));
    setFresh((f) => f.filter((c) => c !== code));
    await load(); onChange();
  };
  const copy = async (text: string) => {
    await navigator.clipboard?.writeText(text).catch(() => undefined);
    setCopied(text);
    window.setTimeout(() => setCopied(null), 1500);
  };

  const unused = list?.filter((i) => !i.used_by_email) ?? [];
  const used = list?.filter((i) => i.used_by_email) ?? [];
  return (
    <Card>
      <SectionTitle title="Invite codes" hint="Each code works for one signup." />
      <form onSubmit={create} className="flex flex-wrap items-end gap-3">
        <label className="text-sm font-medium text-slate-800">
          How many
          <input type="number" min={1} max={50} value={count} onChange={(e) => setCount(Number(e.target.value))}
            className="mt-1 block w-24 rounded-xl border border-slate-300 px-3 py-2 text-base focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/20" />
        </label>
        <Button type="submit" loading={busy} icon="plus">Create codes</Button>
      </form>
      {error && <div className="mt-3"><Alert>{error}</Alert></div>}
      {fresh.length > 0 && (
        <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm font-semibold text-emerald-900">New codes</p>
            <Button variant="secondary" onClick={() => copy(fresh.join("\n"))}>{copied === fresh.join("\n") ? "Copied" : "Copy all"}</Button>
          </div>
          <p className="mt-2 break-all font-mono text-sm text-emerald-950">{fresh.join("  ")}</p>
        </div>
      )}
      <div className="mt-5">
        {!list ? <Spinner /> : unused.length === 0 ? (
          <p className="text-sm text-slate-600">No unused codes.</p>
        ) : (
          <ul className="divide-y divide-slate-200 rounded-xl border border-slate-200">
            {unused.map((i) => (
              <li key={i.code} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
                <code className="font-mono text-sm text-slate-900">{i.code}</code>
                <span className="text-xs text-slate-500">{fmtDate(i.created_at)}</span>
                <span className="ml-auto flex gap-1">
                  <button onClick={() => copy(i.code)} className="rounded-lg px-2.5 py-2 text-sm text-slate-700 hover:bg-slate-100">{copied === i.code ? "Copied" : "Copy"}</button>
                  <button onClick={() => revoke(i.code)} aria-label={`Revoke ${i.code}`} className="rounded-lg p-2 text-slate-500 hover:bg-red-50 hover:text-red-700">
                    <Icon name="trash" className="h-4 w-4" />
                  </button>
                </span>
              </li>
            ))}
          </ul>
        )}
        {used.length > 0 && (
          <details className="mt-3 text-sm">
            <summary className="text-slate-700">Used codes ({used.length})</summary>
            <ul className="mt-2 space-y-1 text-slate-600">
              {used.map((i) => <li key={i.code}><code className="font-mono">{i.code}</code> · {i.used_by_email} · {i.used_at && fmtDate(i.used_at)}</li>)}
            </ul>
          </details>
        )}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------- users + grants

function UserRow({ u, onGranted }: { u: AdminUser; onGranted: () => void }) {
  const [open, setOpen] = useState(false);
  const [ledger, setLedger] = useState<LedgerEntry[] | null>(null);
  const [delta, setDelta] = useState(10);
  const [note, setNote] = useState("");
  const { busy, error, run } = useAsync();
  const { refreshMe, me } = useSession();

  const loadLedger = useCallback(() => api<{ ledger: LedgerEntry[] }>(`/admin/users/${u.id}`).then((d) => setLedger(d.ledger)), [u.id]);
  useEffect(() => { if (open) loadLedger(); }, [open, loadLedger]);

  const grant = async (e: FormEvent) => {
    e.preventDefault();
    const r = await run(() => api(`/admin/credits`, { json: { user_id: u.id, delta, note } }));
    if (r) {
      setNote("");
      await loadLedger();
      onGranted();
      if (me?.id === u.id) refreshMe();
    }
  };

  return (
    <li>
      <button onClick={() => setOpen(!open)} aria-expanded={open}
        className="flex w-full flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-left transition-colors duration-200 hover:bg-slate-50">
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-2 font-medium text-slate-900">
            <span className="truncate">{u.email}</span>{u.is_admin && <Badge tone="brand">Admin</Badge>}
          </span>
          <span className="text-sm text-slate-600">
            #{u.id} · joined {fmtDate(u.created_at)} · {u.jobs} job{u.jobs === 1 ? "" : "s"}{u.active_jobs ? ` (${u.active_jobs} active)` : ""}
          </span>
        </span>
        <span className="text-right">
          <span className="block font-display text-lg">{u.credits}</span>
          <span className="text-xs text-slate-500">credits{u.credits !== u.credits_available ? ` (${u.credits_available} free)` : ""}</span>
        </span>
      </button>
      {open && (
        <div className="space-y-4 border-t border-slate-100 bg-slate-50 px-4 py-4">
          <form onSubmit={grant} className="flex flex-wrap items-end gap-3">
            <label className="text-sm font-medium text-slate-800">
              Credits (+ add, - remove)
              <input type="number" min={-10000} max={10000} value={delta} onChange={(e) => setDelta(Number(e.target.value))}
                className="mt-1 block w-32 rounded-xl border border-slate-300 bg-white px-3 py-2 text-base focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/20" />
            </label>
            <label className="min-w-48 flex-1 text-sm font-medium text-slate-800">
              Reason
              <input required minLength={3} maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. beta tester bonus"
                className="mt-1 block w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-base focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/20" />
            </label>
            <Button type="submit" loading={busy} disabled={delta === 0} icon="coins">{delta < 0 ? "Remove" : "Grant"}</Button>
          </form>
          {error && <Alert>{error}</Alert>}
          <div>
            <p className="mb-2 text-sm font-semibold text-slate-800">Credit history</p>
            {!ledger ? <Spinner /> : (
              <ul className="space-y-1 text-sm">
                {ledger.map((l) => (
                  <li key={l.id} className="flex flex-wrap gap-x-3">
                    <span className={`w-14 font-mono font-semibold ${l.delta < 0 ? "text-red-700" : "text-emerald-700"}`}>{l.delta > 0 ? "+" : ""}{l.delta}</span>
                    <span className="text-slate-800">{l.reason === "job" ? `job #${l.job_id}` : l.reason.replace("_", " ")}</span>
                    {l.note && <span className="text-slate-600">{l.note}</span>}
                    <span className="ml-auto text-slate-500">{fmtDate(l.created_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </li>
  );
}

function Users({ version, onChange }: { version: number; onChange: () => void }) {
  const [q, setQ] = useState("");
  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const t = window.setTimeout(() => {
      api<AdminUser[]>(`/admin/users?q=${encodeURIComponent(q)}`).then(setUsers).catch((e) => setError(e.message));
    }, 250); // debounce typing
    return () => window.clearTimeout(t);
  }, [q, version]);

  return (
    <Card>
      <SectionTitle title="Users" hint="Click a user to grant credits or see their credit history." />
      <label htmlFor="userq" className="sr-only">Search users by email</label>
      <input id="userq" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by email"
        className="mb-4 block w-full rounded-xl border border-slate-300 px-3 py-2.5 text-base focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/20" />
      {error && <Alert>{error}</Alert>}
      {!users ? <Spinner /> : users.length === 0 ? <EmptyState icon="search" title="No users found" /> : (
        <ul className="divide-y divide-slate-200 overflow-hidden rounded-xl border border-slate-200 bg-white">
          {users.map((u) => <UserRow key={u.id} u={u} onGranted={onChange} />)}
        </ul>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- jobs

function Jobs({ version }: { version: number }) {
  const [filter, setFilter] = useState<"all" | JobStatus>("all");
  const [jobs, setJobs] = useState<AdminJob[] | null>(null);
  useEffect(() => {
    setJobs(null);
    api<AdminJob[]>(`/admin/jobs${filter === "all" ? "" : `?status=${filter}`}`).then(setJobs).catch(() => setJobs([]));
  }, [filter, version]);

  return (
    <Card>
      <SectionTitle title="Jobs" hint="Every user's jobs, newest first."
        right={<Segmented label="Job status filter" value={filter} onChange={setFilter}
          options={[{ value: "all", label: "All" }, { value: "running", label: "Running" }, { value: "queued", label: "Queued" }, { value: "failed", label: "Failed" }]} />} />
      {!jobs ? <Spinner /> : jobs.length === 0 ? <EmptyState icon="film" title="No jobs" /> : (
        <ul className="divide-y divide-slate-200 overflow-hidden rounded-xl border border-slate-200">
          {jobs.map((j) => (
            <li key={j.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
              <Badge tone={j.mode === "clip" ? "brand" : "accent"}>{j.mode}</Badge>
              <div className="min-w-0 flex-1">
                <p className="truncate font-medium text-slate-900">#{j.id} {j.source_name || j.kind}</p>
                <p className="text-sm text-slate-600">
                  {j.kind} · {j.email}{j.duration ? ` · ${fmtDuration(j.duration)}` : ""}{j.credits ? ` · ${j.credits} cr` : ""} · {fmtDate(j.created_at)}
                </p>
                {j.error && <p className="text-sm text-red-700">{j.error}</p>}
              </div>
              <StatusBadge status={j.status} />
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- page

export function Admin() {
  const { me } = useSession();
  const [stats, setStats] = useState<Stats | null>(null);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const bump = () => setVersion((v) => v + 1);

  useEffect(() => {
    api<Stats>("/admin/stats").then(setStats).catch((e) => setError(e.message));
  }, [version]);

  if (me && !me.is_admin) return <Alert>Page not found.</Alert>;
  if (error) return <Alert>{error}</Alert>;
  return (
    <div>
      <PageTitle title="Admin" subtitle="Users, jobs, credits and invite codes." />
      {stats && (
        <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-5">
          <Stat label="Users" value={stats.users} />
          <Stat label="Jobs done" value={stats.jobs_by_status.done ?? 0}
            sub={`${stats.jobs_by_status.running ?? 0} running · ${stats.jobs_by_status.queued ?? 0} queued`} />
          <Stat label="Jobs failed" value={stats.jobs_by_status.failed ?? 0} />
          <Stat label="Credits spent" value={stats.credits.spent} sub={`${stats.credits.outstanding} still held by users`} />
          <Stat label="Invites unused" value={stats.invites.unused} sub={`${stats.invites.used} used`} />
        </div>
      )}
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
        <div className="space-y-6">
          <Users version={version} onChange={bump} />
          <Jobs version={version} />
        </div>
        <div>
          <Invites onChange={bump} />
        </div>
      </div>
    </div>
  );
}
