"use client";

import { useQuery } from "@tanstack/react-query";
import { Button, Empty, ErrorNote, Loaded, PageHead, Panel, Tag } from "@/components/ui";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import type { Workers } from "@/lib/types";

export default function WorkersPage() {
  const workers = useQuery({
    queryKey: ["workers"],
    queryFn: () => api<Workers>("GET", "/workers"),
    refetchInterval: 5_000,
  });
  const setPaused = useAction((q: { name: string; paused: boolean }) =>
    api("PUT", `/queues/${q.name}`, { paused: q.paused }),
  );
  return (
    <>
      <PageHead title="Workers" />
      <Loaded query={workers}>
        {(data) => (
          <div className="space-y-6">
            <ErrorNote error={setPaused.error} />
            <Panel title="Queues">
              <ul className="divide-y divide-line text-sm">
                {data.queues.map((queue) => (
                  <li
                    key={queue.name}
                    className="flex flex-wrap items-center justify-between gap-3 py-2"
                  >
                    <span className="flex items-center gap-3">
                      <span className="font-medium">{queue.name}</span>
                      {queue.paused ? (
                        <Tag tone="warn">Paused</Tag>
                      ) : queue.workers_online ? (
                        <Tag tone="good">Running</Tag>
                      ) : (
                        <Tag tone="bad">No worker</Tag>
                      )}
                    </span>
                    <span className="text-muted tabular-nums">
                      {queue.pending} waiting, {queue.processing} working
                    </span>
                    <Button
                      small
                      disabled={setPaused.isPending}
                      onClick={() => setPaused.mutate({ name: queue.name, paused: !queue.paused })}
                    >
                      {queue.paused ? "Resume" : "Pause"}
                    </Button>
                  </li>
                ))}
              </ul>
              <p className="mt-3 text-xs text-muted">
                A paused queue finishes the jobs it is working on, but starts no new ones.
              </p>
            </Panel>
            <Panel title="Workers">
              {data.workers.length ? (
                <ul className="divide-y divide-line text-sm">
                  {data.workers.map((worker) => (
                    <li key={worker.name} className="space-y-1 py-2.5">
                      <p className="flex flex-wrap items-center gap-3">
                        <span className="font-medium break-all">{worker.name}</span>
                        <Tag tone={worker.online ? "good" : "bad"}>
                          {worker.online ? "Online" : "Offline"}
                        </Tag>
                      </p>
                      <p className="text-muted">
                        Queue: {worker.queues.join(", ")}. Working on {worker.running_jobs} of{" "}
                        {worker.concurrency} at once. Started {formatDate(worker.started_at)}. Last
                        seen {formatDate(worker.last_seen_at)}.
                      </p>
                    </li>
                  ))}
                </ul>
              ) : (
                <Empty title="No worker has started">
                  Start Content Factory again. If it stays empty, look at the worker log in Docker
                  Desktop.
                </Empty>
              )}
            </Panel>
          </div>
        )}
      </Loaded>
    </>
  );
}
