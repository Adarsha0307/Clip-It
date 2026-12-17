import type { ReactNode } from "react";

import { useRoute } from "../lib/hooks";
import { useSession } from "../lib/session";
import { Icon } from "./icons";

function Logo() {
  return (
    <a href="#/" className="flex items-center" aria-label="Clip It home">
      <img src="/brand/clipit-badge.svg" alt="Clip It!" width={138} height={40} className="h-9 w-auto sm:h-10" />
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
    <div className="relative flex min-h-screen flex-col overflow-x-clip">
      {/* corner glows (decorative), like light leaking into a dark studio */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-0 -z-0 h-[640px] overflow-hidden">
        <div className="glow -left-40 -top-48 h-[420px] w-[420px] bg-brand-500/30" />
        <div className="glow -right-48 top-24 h-[380px] w-[380px] bg-accent-500/20" />
      </div>
      <header className="sticky top-0 z-20 border-b border-white/5 bg-base/70 backdrop-blur-xl">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
          <Logo />
          {loggedIn && (
            <nav aria-label="Main"
                 className="order-last -mx-1 flex w-full gap-1 overflow-x-auto rounded-full border border-line bg-surface/80 p-1 sm:order-none sm:mx-0 sm:w-auto">
              {[...appLinks, ...(me?.is_admin ? [{ href: "admin", label: "Admin" }] : [])].map((l) => {
                const on = section === l.href;
                return (
                  <a key={l.href} href={`#/${l.href}`} aria-current={on ? "page" : undefined}
                     className={`whitespace-nowrap rounded-full px-4 py-1.5 text-sm font-medium transition-colors duration-200 ${on ? "bg-brand-gradient text-white" : "text-zinc-300 hover:bg-raised hover:text-fg"}`}>
                    {l.label}
                  </a>
                );
              })}
            </nav>
          )}
          {loggedIn ? (
            <div className="flex items-center gap-2">
              <a href="#/dashboard" className="flex min-h-10 items-center gap-1.5 rounded-full border border-brand-500/30 bg-brand-500/10 px-3 text-sm font-semibold text-brand-300 hover:bg-brand-500/15"
                 title={`${me?.credits_available} available (${me?.credits} total, the rest is reserved by running jobs)`}>
                <Icon name="coins" className="h-4 w-4" />
                {me?.credits_available ?? "–"}<span className="max-[400px]:sr-only">credits</span>
              </a>
              <button onClick={logout} className="flex min-h-10 items-center gap-1.5 rounded-full px-3 text-sm font-medium text-zinc-300 hover:bg-raised hover:text-fg" aria-label="Log out">
                <Icon name="logout" className="h-4 w-4" />
                <span className="hidden sm:inline">Log out</span>
              </button>
            </div>
          ) : (
            <div className="flex items-center gap-2">
              <a href="#/login" className="flex min-h-10 items-center rounded-full px-4 text-sm font-medium text-zinc-300 hover:bg-raised hover:text-fg">Log in</a>
              <ArrowPill href="#/signup">Sign up</ArrowPill>
            </div>
          )}
        </div>
      </header>
      <main className="relative z-10 mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:py-10">{children}</main>
      <footer className="relative z-10 border-t border-line">
        <div className="mx-auto flex max-w-6xl flex-col gap-4 px-4 py-8 text-sm text-muted sm:flex-row sm:items-center sm:justify-between">
          <img src="/brand/clipit-logo-ondark.svg" alt="Clip It! Hinglish Shorts studio" width={182} height={60} className="h-11 w-auto" />
          <p className="max-w-md sm:text-right">Files are deleted after 48 hours. All AI runs on our own machine. We never post to your channel.</p>
        </div>
      </footer>
    </div>
  );
}

/** Gradient pill with a white arrow circle: the main call to action. */
export function ArrowPill({ href, children, size = "md" }: { href: string; children: ReactNode; size?: "md" | "lg" }) {
  const lg = size === "lg";
  return (
    <a href={href}
       className={`group inline-flex items-center gap-2 rounded-full bg-brand-gradient font-semibold text-white shadow-lg shadow-brand-500/25 transition duration-200 hover:brightness-110 ${lg ? "min-h-13 py-1.5 pl-1.5 pr-6 text-base" : "min-h-10 py-1 pl-1 pr-4 text-sm"}`}>
      <span className={`flex items-center justify-center rounded-full bg-white text-brand-600 transition-transform duration-200 group-hover:translate-x-0.5 ${lg ? "h-10 w-10" : "h-8 w-8"}`}>
        <Icon name="arrow" className={lg ? "h-5 w-5" : "h-4 w-4"} />
      </span>
      {children}
    </a>
  );
}

export function PageTitle({ title, subtitle, right }: { title: string; subtitle?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-2xl sm:text-3xl">{title}</h1>
        {subtitle && <p className="mt-1 text-muted">{subtitle}</p>}
      </div>
      {right}
    </div>
  );
}
