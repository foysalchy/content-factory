"use client";

import Link from "next/link";
import { formatBytes } from "@/lib/format";
import { uploads, useUploads, type UploadItem } from "@/lib/uploads";
import { Button, Progress } from "./ui";

function describe(item: UploadItem): string {
  switch (item.phase) {
    case "waiting":
      return "Waiting for the upload before it";
    case "retrying":
      return "Connection lost. Trying again by itself";
    case "paused":
      return `Paused at ${formatBytes(item.sent)}`;
    case "done":
      return "Uploaded";
    case "failed":
      return item.error ?? "Failed";
    case "sending":
      return `${formatBytes(item.sent)} of ${formatBytes(item.size)}`;
  }
}

export function UploadTray() {
  const items = useUploads();
  if (!items.length) return null;
  return (
    <section
      aria-label="Uploads"
      className="fixed inset-x-3 bottom-3 rounded-lg border border-line bg-raised shadow-2xl sm:left-auto sm:w-96"
    >
      <div className="flex items-center justify-between border-b border-line px-4 py-2 text-sm">
        <h2 className="font-medium">Uploads</h2>
        {items.some((i) => i.phase === "done") && (
          <Button kind="quiet" small onClick={() => uploads.clearFinished()}>
            Clear finished
          </Button>
        )}
      </div>
      <ul className="max-h-72 divide-y divide-line overflow-y-auto">
        {items.map((item) => (
          <li key={item.key} className="space-y-1.5 px-4 py-3 text-sm">
            <p className="truncate" title={item.name}>
              {item.name}
            </p>
            {item.phase !== "done" && (
              <Progress value={(100 * item.sent) / item.size} label={`Upload of ${item.name}`} />
            )}
            <div className="flex items-center justify-between gap-2">
              <p className={`text-xs ${item.phase === "failed" ? "text-bad" : "text-muted"}`}>
                {describe(item)}
              </p>
              <div className="flex shrink-0">
                {item.phase === "done" ? (
                  <Link
                    href={`/sources/${item.sourceId}`}
                    className="px-2.5 py-1 text-xs text-accent"
                  >
                    Open
                  </Link>
                ) : (
                  <>
                    {item.phase === "paused" || item.phase === "failed" ? (
                      <Button kind="quiet" small onClick={() => uploads.resume(item.key)}>
                        {item.phase === "paused" ? "Resume" : "Try again"}
                      </Button>
                    ) : (
                      <Button kind="quiet" small onClick={() => uploads.pause(item.key)}>
                        Pause
                      </Button>
                    )}
                    <Button kind="quiet" small onClick={() => void uploads.cancel(item.key)}>
                      Cancel
                    </Button>
                  </>
                )}
              </div>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
