import { useEffect, useState, type FormEvent } from "react";

import { Alert, Button, Input } from "../components/ui";
import { api, type PublicConfig } from "../lib/api";
import { navigate, useAsync } from "../lib/hooks";
import { useSession } from "../lib/session";

function Shell({ title, subtitle, children }: { title: string; subtitle: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="relative mx-auto max-w-md py-4 sm:py-8">
      <div aria-hidden="true" className="glow -left-24 top-10 h-64 w-64 bg-brand-500/25" />
      <div aria-hidden="true" className="glow -right-24 bottom-0 h-64 w-64 bg-accent-500/20" />
      <div className="relative text-center">
        <img src="/brand/clipit-icon.svg" alt="" width={56} height={56} className="mx-auto h-14 w-14 drop-shadow-[0_8px_24px_rgba(236,72,153,0.35)]" />
        <h1 className="mt-5 text-3xl sm:text-4xl">{title}</h1>
        <p className="mt-2 text-muted">{subtitle}</p>
      </div>
      <div className="gradient-border relative mt-8 rounded-3xl p-6 shadow-2xl shadow-black/40 sm:p-8">{children}</div>
    </div>
  );
}

export function Login() {
  const { login } = useSession();
  const { busy, error, run } = useAsync();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const res = await run(() => api<{ access_token: string }>("/auth/login", { json: { email, password } }));
    if (res) {
      await login(res.access_token);
      navigate("/dashboard");
    }
  };

  return (
    <Shell title="Log in" subtitle={<>No account yet? <a className="font-semibold text-brand-400 underline-offset-4 hover:underline" href="#/signup">Sign up</a></>}>
      <form onSubmit={submit} className="space-y-4">
        <Input label="Email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
        <Input label="Password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        {error && <Alert>{error}</Alert>}
        <Button type="submit" loading={busy} className="w-full">Log in</Button>
      </form>
    </Shell>
  );
}

export function Signup() {
  const { login } = useSession();
  const { busy, error, run, setError } = useAsync();
  const [form, setForm] = useState({ email: "", password: "", invite_code: "", age_confirmed: false });
  const [cfg, setCfg] = useState<PublicConfig | null>(null);
  useEffect(() => {
    api<PublicConfig>("/config/public").then(setCfg).catch(() => undefined);
  }, []);
  const required = cfg?.invite_required ?? false;
  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm({ ...form, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!form.age_confirmed) {
      setError("Please confirm you are 18 or older.");
      return;
    }
    const res = await run(() => api<{ access_token: string }>("/auth/signup", { json: form }));
    if (res) {
      await login(res.access_token);
      navigate("/dashboard");
    }
  };

  return (
    <Shell title="Create your account" subtitle={<>Already have one? <a className="font-semibold text-brand-400 underline-offset-4 hover:underline" href="#/login">Log in</a></>}>
      <form onSubmit={submit} className="space-y-4">
        <Input label={required ? "Invite code" : "Invite code (optional)"} required={required} value={form.invite_code} onChange={set("invite_code")}
          hint={required ? "Clip It is invite-only for now." : "Have a code? Enter it. Otherwise leave this empty."} autoComplete="off" />
        <Input label="Email" type="email" autoComplete="email" required value={form.email} onChange={set("email")} />
        <Input label="Password" type="password" autoComplete="new-password" required minLength={8} value={form.password} onChange={set("password")} hint="At least 8 characters." />
        <label className="flex min-h-11 items-start gap-3 rounded-xl border border-line bg-raised p-3 text-sm text-fg">
          <input type="checkbox" className="mt-0.5 h-5 w-5 accent-brand-500" checked={form.age_confirmed} onChange={set("age_confirmed")} />
          <span>I am 18 or older.</span>
        </label>
        {error && <Alert>{error}</Alert>}
        <Button type="submit" loading={busy} className="w-full">Create account</Button>
        <p className="text-sm text-muted">You get {cfg?.signup_credits ?? 30} free credits. Files are deleted after 48 hours.</p>
      </form>
    </Shell>
  );
}
