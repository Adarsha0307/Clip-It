// API client. Same origin in prod (FastAPI serves dist) and via the Vite proxy in dev: no CORS.
// The Bearer token lives in localStorage; media files (<video>/<audio>) use the HttpOnly media cookie
// the server sets at login, because those tags cannot send an Authorization header.

const TOKEN_KEY = "clipper_token";

export const auth = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

type Detail = string | { msg?: string; loc?: (string | number)[] }[] | undefined;

function readable(detail: Detail, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) {
    // FastAPI 422: [{loc: ["body", "topic"], msg: "..."}]
    return detail
      .map((d) => {
        const field = d.loc?.filter((x) => x !== "body").join(".");
        return field ? `${field}: ${d.msg}` : d.msg;
      })
      .join("; ");
  }
  return status >= 500 ? "Server error, please try again." : `Request failed (${status})`;
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

export async function api<T>(path: string, opts: { method?: string; json?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  const token = auth.get();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (opts.json !== undefined) headers["Content-Type"] = "application/json";
  let res: Response;
  try {
    res = await fetch(path, {
      method: opts.method ?? (opts.json !== undefined ? "POST" : "GET"),
      headers,
      body: opts.json !== undefined ? JSON.stringify(opts.json) : undefined,
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Is it running?");
  }
  if (res.status === 204) return undefined as T;
  const isJson = (res.headers.get("content-type") || "").includes("application/json");
  // a 200 HTML page means the request never reached the API (e.g. a path missing from the dev proxy):
  // fail loudly instead of handing the caller an empty object
  if (res.ok && !isJson) throw new ApiError(res.status, "Unexpected response from the server.");
  const data = isJson ? await res.json().catch(() => ({})) : {};
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/auth/")) onUnauthorized();
    throw new ApiError(res.status, readable(data.detail, res.status));
  }
  return data as T;
}

/** Multipart upload with progress (fetch has no upload progress events, XHR does). */
export function upload<T>(path: string, file: File | Blob, filename: string, onProgress?: (pct: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", path);
    const token = auth.get();
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onload = () => {
      let data: { detail?: Detail } = {};
      try {
        data = JSON.parse(xhr.responseText || "{}");
      } catch {
        /* non-JSON error page */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data as T);
      else {
        if (xhr.status === 401) onUnauthorized();
        reject(new ApiError(xhr.status, readable(data.detail, xhr.status)));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, "Upload failed: connection lost."));
    const form = new FormData();
    form.append("file", file, filename);
    xhr.send(form);
  });
}

// ---------------------------------------------------------------- types (mirror the backend JSON)

export type JobStatus = "queued" | "running" | "done" | "failed";

export interface ClipResult {
  start: number;
  end: number;
  duration: number;
  title: string;
  encoder?: string;
  render_seconds?: number;
  size_bytes?: number;
  url: string;
}

export interface Attribution {
  author: string;
  author_url?: string;
  pexels_url?: string;
  text: string;
}

export interface Job {
  id: number;
  mode: "clip" | "create";
  kind: "transcribe" | "render" | "create_script" | "create_voice" | "create_render" | "create_auto";
  status: JobStatus;
  progress: number;
  error: string | null;
  source_name: string | null;
  duration: number | null;
  credits: number | null;
  width?: number | null;
  height?: number | null;
  still_video?: boolean;
  parent_id: number | null;
  result: {
    word_count?: number;
    duration?: number;
    device?: string;
    model?: string;
    transcribe_seconds?: number;
    clips?: ClipResult[];
    caption_script?: string;
    translit_method?: string | null;
    attribution?: Attribution[];
    source?: string;
    voice?: string;
    warning?: string;
    visuals_mode?: "auto" | "own";
    headlines?: string[];
  };
  created_at: string;
  finished_at: string | null;
}

export interface Me {
  id: number;
  email: string;
  is_admin: boolean;
  credits: number;
  credits_available: number;
}

export interface Word {
  w: string;
  start: number;
  end: number;
}

export interface Segment {
  id: number;
  start: number;
  end: number;
  text: string;
  words: Word[];
}

export interface Transcript {
  language: string;
  duration: number;
  segments: Segment[];
  edited?: boolean;
}

export interface SuggestedClip {
  start: number;
  end: number;
  duration: number;
  title: string;
  reason: string;
  text: string;
}

export interface Suggestions {
  method: "llm" | "llm+heuristic" | "heuristic";
  clips: SuggestedClip[];
  note?: string;
  llm_error?: string;
}

export interface Script {
  hook: string;
  lines: string[];
  cta: string;
}

export interface Visual {
  n: number;
  kind: "upload" | "pexels";
  width: number;
  height: number;
  duration: number;
  portrait: boolean;
  attribution: Attribution | null;
  url: string;
}

export interface Project {
  project: Job;
  topic: string;
  tone: string;
  length_seconds: number;
  pasted?: boolean;
  script: Script | null;
  script_words: number;
  max_words: number;
  voice: { latest: Job | null; ready: boolean; ready_job_id: number | null; url: string | null };
  visuals: Visual[];
  max_visuals: number;
  renders: Job[];
  credits_per_short: number;
  tts: { available: boolean; reason: string };
  stock: { available: boolean };
}

export interface StockResult {
  id: number;
  width: number;
  height: number;
  duration: number;
  portrait: boolean;
  image: string;
  preview: string | null;
  author: string;
  author_url: string;
  pexels_url: string;
}

export interface PublicConfig {
  signup_credits: number;
  clip_credits_per_minute: number;
  create_credits_per_short: number;
  packs: { id: string; credits: number; price_inr: number }[];
  retention_hours: number;
  max_video_minutes: number;
  invite_required: boolean;
  invite_request_url: string;
  demo_video_url: string;
}
