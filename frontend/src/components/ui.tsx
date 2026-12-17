import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";
import { useId } from "react";

import type { JobStatus } from "../lib/api";
import { Icon, type IconName } from "./icons";

type Variant = "primary" | "secondary" | "ghost" | "danger" | "accent";

const variants: Record<Variant, string> = {
  primary: "bg-brand-gradient text-white shadow-lg shadow-brand-500/20 hover:brightness-110 disabled:opacity-50 disabled:shadow-none",
  accent: "bg-accent-500 text-white hover:bg-accent-400 disabled:opacity-50",
  secondary: "bg-raised text-fg border border-line-strong hover:border-subtle hover:bg-line disabled:opacity-50",
  ghost: "text-zinc-300 hover:bg-raised hover:text-fg disabled:opacity-50",
  danger: "bg-transparent text-red-400 border border-red-500/30 hover:bg-red-500/10 disabled:opacity-50",
};

export function Button({ variant = "primary", loading = false, icon, children, className = "", disabled, ...rest }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; loading?: boolean; icon?: IconName }) {
  return (
    <button
      className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-full px-5 py-2 text-sm font-semibold transition duration-200 ${variants[variant]} ${className}`}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? <Spinner /> : icon ? <Icon name={icon} className="h-4 w-4" /> : null}
      {children}
    </button>
  );
}

/** Link styled as a button (hash routes or downloads). */
export function LinkButton({ href, variant = "primary", icon, children, className = "", ...rest }:
  { href: string; variant?: Variant; icon?: IconName; children: ReactNode; className?: string; download?: boolean | string; target?: string; rel?: string }) {
  return (
    <a href={href} className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-full px-5 py-2 text-sm font-semibold transition duration-200 ${variants[variant]} ${className}`} {...rest}>
      {icon && <Icon name={icon} className="h-4 w-4" />}
      {children}
    </a>
  );
}

export function Spinner({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg className={`animate-spin ${className}`} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="12" cy="12" r="10" stroke="currentColor" strokeOpacity="0.25" strokeWidth="4" />
      <path d="M22 12a10 10 0 0 0-10-10" stroke="currentColor" strokeWidth="4" strokeLinecap="round" />
    </svg>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`rounded-3xl border border-line bg-surface p-5 sm:p-6 ${className}`}>{children}</section>;
}

export function SectionTitle({ step, title, hint, right }: { step?: number; title: string; hint?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h2 className="flex items-center gap-2 text-lg">
          {step !== undefined && (
            <span className="flex h-7 w-7 items-center justify-center rounded-full bg-brand-gradient text-sm text-white">{step}</span>
          )}
          {title}
        </h2>
        {hint && <p className="mt-1 text-sm text-muted">{hint}</p>}
      </div>
      {right}
    </div>
  );
}

export function Alert({ kind = "error", children }: { kind?: "error" | "info" | "warning" | "success"; children: ReactNode }) {
  const styles = {
    error: "border-red-500/30 bg-red-500/10 text-red-300",
    info: "border-sky-500/30 bg-sky-500/10 text-sky-200",
    warning: "border-amber-500/30 bg-amber-500/10 text-amber-200",
    success: "border-emerald-500/30 bg-emerald-500/10 text-emerald-200",
  }[kind];
  const icon: IconName = kind === "success" ? "check" : kind === "info" ? "sparkles" : "alert";
  return (
    <div role={kind === "error" ? "alert" : "status"} className={`flex gap-2 rounded-xl border px-4 py-3 text-sm ${styles}`}>
      <Icon name={icon} className="mt-0.5 h-4 w-4 shrink-0" />
      <div>{children}</div>
    </div>
  );
}

function FieldShell({ id, label, hint, error, children }: { id: string; label: string; hint?: ReactNode; error?: string | null; children: ReactNode }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium text-fg">{label}</label>
      {children}
      {error ? <p className="text-sm text-red-400">{error}</p> : hint ? <p className="text-sm text-muted">{hint}</p> : null}
    </div>
  );
}

const inputCls = "block w-full rounded-xl border border-line-strong bg-raised px-3 py-2.5 text-base text-fg placeholder:text-subtle focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/25";

export function Input({ label, hint, error, ...rest }: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: ReactNode; error?: string | null }) {
  const id = useId();
  return <FieldShell id={id} label={label} hint={hint} error={error}><input id={id} className={inputCls} {...rest} /></FieldShell>;
}

export function Textarea({ label, hint, error, ...rest }: TextareaHTMLAttributes<HTMLTextAreaElement> & { label: string; hint?: ReactNode; error?: string | null }) {
  const id = useId();
  return <FieldShell id={id} label={label} hint={hint} error={error}><textarea id={id} className={inputCls} {...rest} /></FieldShell>;
}

export function Select({ label, hint, children, ...rest }: SelectHTMLAttributes<HTMLSelectElement> & { label: string; hint?: ReactNode }) {
  const id = useId();
  return <FieldShell id={id} label={label} hint={hint}><select id={id} className={inputCls} {...rest}>{children}</select></FieldShell>;
}

export function ProgressBar({ value, label }: { value: number; label?: string }) {
  return (
    <div>
      {label && <div className="mb-1 flex justify-between text-sm text-muted"><span>{label}</span><span>{Math.round(value)}%</span></div>}
      <div className="h-2.5 overflow-hidden rounded-full bg-line" role="progressbar" aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
        <div className="h-full rounded-full bg-brand-gradient transition-[width] duration-300" style={{ width: `${Math.max(2, value)}%` }} />
      </div>
    </div>
  );
}

const statusStyle: Record<JobStatus, string> = {
  queued: "bg-line text-zinc-300",
  running: "bg-sky-500/15 text-sky-300",
  done: "bg-emerald-500/15 text-emerald-300",
  failed: "bg-red-500/15 text-red-300",
};
const statusText: Record<JobStatus, string> = { queued: "Queued", running: "Working", done: "Done", failed: "Failed" };

export function StatusBadge({ status }: { status: JobStatus }) {
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${statusStyle[status]}`}>
      {status === "running" && <Spinner className="h-3 w-3" />}
      {statusText[status]}
    </span>
  );
}

export function Badge({ children, tone = "slate" }: { children: ReactNode; tone?: "slate" | "brand" | "accent" }) {
  const t = { slate: "bg-line text-zinc-300", brand: "bg-brand-500/15 text-brand-300", accent: "bg-orange-500/15 text-orange-300" }[tone];
  return <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ${t}`}>{children}</span>;
}

/** Two-option toggle (e.g. caption script). */
export function Segmented<T extends string>({ value, onChange, options, label }: { value: T; onChange: (v: T) => void; options: { value: T; label: string }[]; label: string }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-full border border-line-strong bg-raised p-1">
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={value === o.value} onClick={() => onChange(o.value)}
          className={`min-h-9 rounded-full px-4 text-sm font-semibold transition-colors duration-200 ${value === o.value ? "bg-brand-gradient text-white" : "text-zinc-300 hover:bg-line"}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function EmptyState({ icon, title, children }: { icon: IconName; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center rounded-2xl border border-dashed border-line-strong px-6 py-10 text-center">
      <Icon name={icon} className="h-8 w-8 text-subtle" />
      <p className="mt-3 font-semibold text-fg">{title}</p>
      {children && <div className="mt-1 text-sm text-muted">{children}</div>}
    </div>
  );
}
