import { useEffect, useRef, useState } from "react";

import { Alert, Button } from "./ui";

// Chrome/Firefox record webm/opus; Safari records mp4/aac. The server accepts both.
const TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];

function pickType(): string | undefined {
  if (typeof MediaRecorder === "undefined") return undefined;
  return TYPES.find((t) => MediaRecorder.isTypeSupported(t));
}

export function Recorder({ maxSeconds, script, onUse, busy }: {
  maxSeconds: number; script?: string; onUse: (blob: Blob, filename: string) => void; busy?: boolean;
}) {
  const [state, setState] = useState<"idle" | "recording" | "recorded">("idle");
  const [seconds, setSeconds] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [blob, setBlob] = useState<Blob | null>(null);
  const [url, setUrl] = useState<string | null>(null);
  const rec = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const supported = typeof window !== "undefined" && !!navigator.mediaDevices?.getUserMedia && !!pickType();

  useEffect(() => () => {
    window.clearInterval(timer.current);
    stream.current?.getTracks().forEach((t) => t.stop());
  }, []);
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);

  const start = async () => {
    setError(null);
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      stream.current = s;
      const type = pickType()!;
      const r = new MediaRecorder(s, { mimeType: type });
      const chunks: BlobPart[] = [];
      r.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      r.onstop = () => {
        s.getTracks().forEach((t) => t.stop());
        const b = new Blob(chunks, { type: type.split(";")[0] });
        setBlob(b);
        setUrl(URL.createObjectURL(b));
        setState("recorded");
      };
      rec.current = r;
      r.start(250);
      setSeconds(0);
      setState("recording");
      const t0 = Date.now();
      timer.current = window.setInterval(() => {
        const s2 = Math.floor((Date.now() - t0) / 1000);
        setSeconds(s2);
        if (s2 >= maxSeconds) stop();
      }, 250);
    } catch (e) {
      setError(e instanceof DOMException && e.name === "NotAllowedError"
        ? "Microphone permission was denied. Allow it in the browser's address bar and try again."
        : "Could not start the microphone.");
    }
  };

  const stop = () => {
    window.clearInterval(timer.current);
    if (rec.current?.state === "recording") rec.current.stop();
  };

  if (!supported) {
    return <Alert kind="info">This browser cannot record audio here. Upload a recording instead (recording needs HTTPS or localhost).</Alert>;
  }

  const ext = blob?.type.includes("mp4") ? "m4a" : blob?.type.includes("ogg") ? "ogg" : "webm";
  return (
    <div className="space-y-4">
      {script && state !== "recorded" && (
        <div className="max-h-48 overflow-y-auto rounded-xl bg-slate-900 p-4 text-lg leading-relaxed text-white" aria-label="Script to read">
          {script}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        {state !== "recording" ? (
          <Button onClick={start} icon="mic" variant={state === "recorded" ? "secondary" : "primary"}>
            {state === "recorded" ? "Record again" : "Start recording"}
          </Button>
        ) : (
          <Button onClick={stop} icon="square" variant="danger">Stop</Button>
        )}
        {state === "recording" && (
          <span className="flex items-center gap-2 font-mono text-sm text-red-700" aria-live="polite">
            <span className="h-2.5 w-2.5 animate-pulse rounded-full bg-red-600" />
            {seconds}s / {maxSeconds}s
          </span>
        )}
      </div>
      {state === "recorded" && url && blob && (
        <div className="space-y-3 rounded-xl border border-slate-200 p-4">
          <audio src={url} controls className="w-full" aria-label="Your recording" />
          <Button onClick={() => onUse(blob, `voice.${ext}`)} loading={busy} icon="check">Use this recording</Button>
        </div>
      )}
      {error && <Alert>{error}</Alert>}
    </div>
  );
}
