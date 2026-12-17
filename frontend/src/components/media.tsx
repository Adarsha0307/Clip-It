import { forwardRef, useImperativeHandle, useRef, useState, type DragEvent } from "react";

import { fmtBytes } from "../lib/hooks";
import { Icon } from "./icons";
import { LinkButton } from "./ui";

/** Click-or-drop file picker (keyboard accessible: it's a real <input type=file> behind a label). */
export function FileDrop({ accept, label, hint, onFile, disabled }: {
  accept: string; label: string; hint?: string; onFile: (f: File) => void; disabled?: boolean;
}) {
  const [over, setOver] = useState(false);
  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    const f = e.dataTransfer.files?.[0];
    if (f && !disabled) onFile(f);
  };
  return (
    <label
      onDragOver={(e) => { e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={drop}
      className={`flex min-h-36 flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed px-6 py-8 text-center transition-colors duration-200 ${
        disabled ? "cursor-not-allowed border-slate-200 bg-slate-50 opacity-60" : over ? "border-brand-600 bg-brand-50" : "border-slate-300 bg-white hover:border-brand-500 hover:bg-brand-50/50"}`}
    >
      <Icon name="upload" className="h-8 w-8 text-brand-600" />
      <span className="font-semibold text-slate-900">{label}</span>
      {hint && <span className="text-sm text-slate-600">{hint}</span>}
      <input type="file" accept={accept} className="sr-only" disabled={disabled}
             onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = ""; }} />
    </label>
  );
}

export interface RangePlayerHandle {
  play: (start: number, end?: number) => void;
  currentTime: () => number;
}

export type Framing = "fit" | "left" | "center" | "right";

/** Where the kept 9:16 area sits on the player, in % of the player box (16:9, video letterboxed inside). */
function cropBox(framing: Framing, vw: number, vh: number) {
  if (framing === "fit" || !vw || !vh) return null;
  const src = vw / vh, box = 16 / 9;
  const cw = src >= box ? 100 : (src / box) * 100;   // displayed picture inside the player
  const ch = src >= box ? (box / src) * 100 : 100;
  const f = Math.min(1, 9 / 16 / src);               // share of the picture width a 9:16 crop keeps
  const off = framing === "left" ? 0 : framing === "center" ? (1 - f) / 2 : 1 - f;
  return { left: (100 - cw) / 2 + off * cw, top: (100 - ch) / 2, width: f * cw, height: ch };
}

/** Source video player that can play just a [start, end] range (clip previews, transcript lines).
 * With `crop`, a box shows which part of the frame a Left/Center/Right clip keeps. */
export const RangePlayer = forwardRef<RangePlayerHandle, { src: string; className?: string; crop?: Framing }>(function RangePlayer({ src, className = "", crop = "fit" }, ref) {
  const video = useRef<HTMLVideoElement>(null);
  const stopAt = useRef<number | null>(null);
  const [failed, setFailed] = useState(false);
  const [dims, setDims] = useState<[number, number]>([0, 0]);
  const box = cropBox(crop, dims[0], dims[1]);
  useImperativeHandle(ref, () => ({
    play(start, end) {
      const v = video.current;
      if (!v) return;
      stopAt.current = end ?? null;
      v.currentTime = start;
      v.play().catch(() => undefined);
    },
    currentTime: () => video.current?.currentTime ?? 0,
  }));
  if (failed) {
    return <div className={`flex aspect-video items-center justify-center rounded-2xl bg-slate-100 p-4 text-center text-sm text-slate-600 ${className}`}>
      Preview unavailable (the source file may have been deleted after 48 hours).
    </div>;
  }
  return (
    <div className="relative overflow-hidden rounded-2xl">
    <video
      ref={video}
      src={src}
      controls
      playsInline
      preload="metadata"
      onLoadedMetadata={(e) => setDims([e.currentTarget.videoWidth, e.currentTarget.videoHeight])}
      onError={() => setFailed(true)}
      onTimeUpdate={(e) => {
        const v = e.currentTarget;
        if (stopAt.current !== null && v.currentTime >= stopAt.current) {
          v.pause();
          stopAt.current = null;
        }
      }}
      onSeeking={(e) => {
        // user scrubbing far outside the range cancels the auto-stop
        if (stopAt.current !== null && Math.abs(e.currentTarget.currentTime - stopAt.current) > 120) stopAt.current = null;
      }}
      className={`block aspect-video w-full bg-black ${className}`}
      aria-label="Source video"
    />
    {box && (
      // dim what the clip will cut away; the bright box is the 9:16 part that is kept
      <div aria-hidden="true" className="pointer-events-none absolute rounded-md border-2 border-yellow-300 transition-all duration-200"
        style={{ left: `${box.left}%`, top: `${box.top}%`, width: `${box.width}%`, height: `${box.height}%`,
                 boxShadow: "0 0 0 9999px rgba(0,0,0,0.55)" }}>
        <span className="absolute left-1 top-1 rounded bg-yellow-300 px-1.5 text-[11px] font-bold text-slate-900">9:16</span>
      </div>
    )}
    </div>
  );
});

/** A finished vertical Short with preview + download (served via the media cookie). */
export function ShortResult({ url, title, sub, size }: { url: string; title: string; sub?: string; size?: number }) {
  return (
    <figure className="flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white">
      <video src={`${url}?download=false`} controls playsInline preload="metadata" className="aspect-[9/16] w-full bg-black" aria-label={`Preview: ${title}`} />
      <figcaption className="flex flex-1 flex-col gap-3 p-3">
        <div>
          <p className="line-clamp-2 font-semibold text-slate-900">{title}</p>
          {(sub || size) && <p className="text-xs text-slate-600">{[sub, fmtBytes(size)].filter(Boolean).join(" · ")}</p>}
        </div>
        <LinkButton href={url} variant="secondary" icon="download" className="mt-auto w-full">Download MP4</LinkButton>
      </figcaption>
    </figure>
  );
}
