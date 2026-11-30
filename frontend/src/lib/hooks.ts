import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

// ---------------------------------------------------------------- hash router (no dependency)
// Hash routes (#/clip/12) never collide with API paths (/jobs/12) in the Vite proxy or in production.

function subscribe(cb: () => void) {
  window.addEventListener("hashchange", cb);
  return () => window.removeEventListener("hashchange", cb);
}

export function useRoute(): string {
  return useSyncExternalStore(subscribe, () => window.location.hash.replace(/^#\/?/, "").split("?")[0]);
}

export function navigate(path: string) {
  window.location.hash = path.startsWith("/") ? path : `/${path}`;
  window.scrollTo({ top: 0 });
}

/** match("clip/:id", "clip/12") -> {id: "12"} | null */
export function match(pattern: string, route: string): Record<string, string> | null {
  const p = pattern.split("/");
  const r = route.split("/").filter((x, i) => x !== "" || i === 0);
  if (p.length !== r.length) return null;
  const out: Record<string, string> = {};
  for (let i = 0; i < p.length; i++) {
    if (p[i].startsWith(":")) out[p[i].slice(1)] = decodeURIComponent(r[i]);
    else if (p[i] !== r[i]) return null;
  }
  return out;
}

// ---------------------------------------------------------------- data loading + polling

/** Load once, then re-run `load` every `ms` while `shouldPoll(data)` is true. */
export function usePolling<T>(load: () => Promise<T>, shouldPoll: (d: T) => boolean, ms = 2000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const loadRef = useRef(load);
  const pollRef = useRef(shouldPoll);
  loadRef.current = load;
  pollRef.current = shouldPoll;

  const refresh = useCallback(async () => {
    try {
      const d = await loadRef.current();
      setData(d);
      setError(null);
      return d;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return null;
    }
  }, []);

  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    const tick = async () => {
      const d = await refresh();
      if (alive && d !== null && pollRef.current(d)) timer = window.setTimeout(tick, ms);
    };
    tick();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [refresh, ms]);

  // callers call refresh() after an action; restart polling if the new data needs it
  const refreshAndPoll = useCallback(async () => {
    const d = await refresh();
    if (d !== null && pollRef.current(d)) {
      const again = async () => {
        const n = await refresh();
        if (n !== null && pollRef.current(n)) window.setTimeout(again, ms);
      };
      window.setTimeout(again, ms);
    }
  }, [refresh, ms]);

  return { data, error, refresh: refreshAndPoll, setData };
}

export function useAsync() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, setError, run };
}

// ---------------------------------------------------------------- formatting

export function fmtTime(s: number): string {
  const m = Math.floor(s / 60);
  const sec = s - m * 60;
  return `${m}:${sec.toFixed(1).padStart(4, "0")}`;
}

export function fmtDuration(s: number | null | undefined): string {
  if (s == null) return "";
  if (s < 60) return `${Math.round(s)} s`;
  const m = Math.floor(s / 60);
  const r = Math.round(s % 60);
  return r ? `${m} min ${r} s` : `${m} min`;
}

export function fmtDate(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function fmtBytes(n?: number): string {
  if (!n) return "";
  return n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.round(n / 1e3)} KB`;
}

export const active = (s: string) => s === "queued" || s === "running";
