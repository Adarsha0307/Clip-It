import type { ReactNode } from "react";

import { useRoute } from "../lib/hooks";
import { useSession } from "../lib/session";
import { Icon } from "./icons";

function Logo() {
  return (
    <a href="#/" className="flex items-center gap-2 font-display text-lg text-slate-900" aria-label="Clip It home">
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand-600 text-white">
        <Icon name="play" className="h-4 w-4" fill="currentColor" />
      </span>
      <span>Clip It!</span>
    </a>
  );
}

const appLinks = [
  { href: "dashboard", label: "Dashboard" },
  { href: "clip", label: "Clip a video" },
  { href: "create", label: "Create a Short" },
];

export function Layout({ children }: { children: ReactNode }) {
  const { me, loggedIn, logout } = useSession();
  const route = useRoute();
  const section = route.split("/")[0];

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
          <Logo />
          {loggedIn && (
            <nav aria-label="Main" className="order-last -mx-1 flex w-full gap-1 overflow-x-auto sm:order-none sm:mx-0 sm:w-auto">
              {[...appLinks, ...(me?.is_admin ? [{ href: "admin", label: "Admin" }] : [])].map((l) => {
                const on = section === l.href;
                return (
                  <a key={l.href} href={`#/${l.href}`} aria-current={on ? "page" : undefined}
                     className={`whitespace-nowrap rounded-full px-3 py-2 text-sm font-medium transition-colors duration-200 ${on ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-100"}`}>
                    {l.label}
                  </a>
                );
              })}
            </nav>
          )}
          {loggedIn ? (
            <div className="flex items-center gap-2">
              <a href="#/dashboard" className="flex min-h-10 items-center gap-1.5 rounded-full bg-brand-50 px-3 text-sm font-semibold text-brand-800 hover:bg-brand-100"
                 title={`${me?.credits_available} available (${me?.credits} total, the rest is reserved by running jobs)`}>
                <Icon name="coins" className="h-4 w-4" />
                {me?.credits_available ?? "–"}<span className="max-[400px]:sr-only">credits</span>
              </a>
              <button onClick={logout} className="flex min-h-10 items-center gap-1.5 rounded-full px-3 text-sm font-medium text-slate-700 hover:bg-slate-100" aria-label="Log out">
                <Icon name="logout" className="h-4 w-4" />
                <span className="hidden sm:inline">Log out</span>
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-2">
              <a href="#/login" className="min-h-10 rounded-full px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">Log in</a>
              <a href="#/signup" className="min-h-10 rounded-full bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700">Sign up</a>
            </div>
          )}
        </div>
      </header>
      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:py-10">{children}</main>
      <footer className="border-t border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-col gap-2 px-4 py-6 text-sm text-slate-600 sm:flex-row sm:justify-between">
          <p>Files are deleted after 48 hours. All AI runs on our own machine. We never post to your channel.</p>
          <p>Clip It</p>
        </div>
      </footer>
    </div>
  );
}

export function PageTitle({ title, subtitle, right }: { title: string; subtitle?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl sm:text-3xl">{title}</h1>
        {subtitle && <p className="mt-1 text-slate-600">{subtitle}</p>}
      </div>
      {right}
    </div>
  );
}
