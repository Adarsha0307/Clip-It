import { useState, type FormEvent } from "react";

import { Alert, Button, Card, Input } from "../components/ui";
import { api } from "../lib/api";
import { navigate, useAsync } from "../lib/hooks";
import { useSession } from "../lib/session";

function Shell({ title, subtitle, children }: { title: string; subtitle: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="mx-auto max-w-md">
      <h1 className="text-2xl sm:text-3xl">{title}</h1>
      <p className="mt-1 text-slate-600">{subtitle}</p>
      <Card className="mt-6">{children}</Card>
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
    <Shell title="Log in" subtitle={<>No account yet? <a className="font-semibold text-brand-700 underline" href="#/signup">Sign up</a></>}>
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
    <Shell title="Create your account" subtitle={<>Already have one? <a className="font-semibold text-brand-700 underline" href="#/login">Log in</a></>}>
      <form onSubmit={submit} className="space-y-4">
        <Input label="Invite code" required minLength={4} value={form.invite_code} onChange={set("invite_code")} hint="Clip It is invite-only for now." autoComplete="off" />
        <Input label="Email" type="email" autoComplete="email" required value={form.email} onChange={set("email")} />
        <Input label="Password" type="password" autoComplete="new-password" required minLength={8} value={form.password} onChange={set("password")} hint="At least 8 characters." />
        <label className="flex min-h-11 items-start gap-3 rounded-xl border border-slate-200 p-3 text-sm text-slate-800">
          <input type="checkbox" className="mt-0.5 h-5 w-5 accent-brand-600" checked={form.age_confirmed} onChange={set("age_confirmed")} />
          <span>I am 18 or older.</span>
        </label>
        {error && <Alert>{error}</Alert>}
        <Button type="submit" loading={busy} className="w-full">Create account</Button>
        <p className="text-sm text-slate-600">You get 30 free credits. Files are deleted after 48 hours.</p>
      </form>
    </Shell>
  );
}
