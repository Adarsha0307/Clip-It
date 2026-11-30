import { useState } from "react";

import { PageTitle } from "../components/Layout";
import { FileDrop } from "../components/media";
import { Alert, Card, ProgressBar } from "../components/ui";
import { upload, type Job } from "../lib/api";
import { navigate } from "../lib/hooks";
import { useSession } from "../lib/session";

const ACCEPT = ".mp4,.mov,.mkv,.webm,.m4v,.avi,video/*";
const MAX_MB = 500;

export function ClipNew() {
  const { me, refreshMe } = useSession();
  const [pct, setPct] = useState<number | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);

  const start = async (f: File) => {
    setError(null);
    if (f.size > MAX_MB * 1024 * 1024) {
      setError(`That file is ${(f.size / 1e6).toFixed(0)} MB; the limit is ${MAX_MB} MB.`);
      return;
    }
    setName(f.name);
    setPct(0);
    try {
      const job = await upload<Job>("/jobs", f, f.name, setPct);
      await refreshMe();
      navigate(`/clip/${job.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setPct(null);
    }
  };

  return (
    <div className="mx-auto max-w-2xl">
      <PageTitle title="Clip a long video" subtitle="Hindi or Hinglish talk, podcast or vlog. We find the best moments." />
      <Card>
        {pct === null ? (
          <FileDrop accept={ACCEPT} label="Choose a video or drop it here" onFile={start}
                    hint={`MP4, MOV, MKV or WebM · up to 60 min and ${MAX_MB} MB · 1 credit per minute (you have ${me?.credits_available ?? "–"})`} />
        ) : (
          <div className="space-y-3 py-6">
            <p className="truncate font-medium">{name}</p>
            <ProgressBar value={pct} label={pct < 100 ? "Uploading" : "Checking the video"} />
            <p className="text-sm text-slate-600">Keep this tab open until the upload finishes.</p>
          </div>
        )}
        {error && <div className="mt-4"><Alert>{error}</Alert></div>}
      </Card>
      <ul className="mt-6 space-y-2 text-sm text-slate-600">
        <li>The video needs an audio track. We check it before using any credits.</li>
        <li>Credits are only used once the transcript is ready.</li>
        <li>Your files are deleted after 48 hours.</li>
      </ul>
    </div>
  );
}
