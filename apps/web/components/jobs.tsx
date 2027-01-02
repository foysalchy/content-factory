"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { formatDate, formatElapsed, stepName } from "@/lib/format";
import { useAction, useCan } from "@/lib/hooks";
import type { Job, JobDetail, JobListItem } from "@/lib/types";
import { Button, ErrorNote, Loaded, Modal, Progress, Status } from "./ui";

export function JobRows({ jobs }: { jobs: (Job | JobListItem)[] }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <>
      <ul className="divide-y divide-line">
        {jobs.map((job) => (
          <li key={job.id}>
            <button
              type="button"
              onClick={() => setOpen(job.id)}
              className="grid w-full grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1.5 py-2.5 text-left text-sm hover:text-accent"
            >
              <span className="min-w-0">
                <span className="block font-medium">{stepName(job.worker_type)}</span>
                {"project_name" in job && (
                  <span className="block truncate text-xs text-muted">
                    {job.source_title ?? job.project_name}
                  </span>
                )}
              </span>
              <Status value={job.status} />
              {job.status === "processing" && (
                <span className="col-span-2">
                  <Progress value={job.progress} label={stepName(job.worker_type)} />
                </span>
              )}
              {job.error_message && job.status !== "completed" && (
                <span className="col-span-2 text-xs text-bad">
                  {job.error_message}
                  {job.status === "pending" &&
                    ` Trying again (${job.retry_count} of ${job.max_retries}).`}
                </span>
              )}
            </button>
          </li>
        ))}
      </ul>
      {open && <JobModal id={open} onClose={() => setOpen(null)} />}
    </>
  );
}

function JobModal({ id, onClose }: { id: string; onClose: () => void }) {
  const can = useCan();
  const job = useQuery({
    queryKey: ["job", id],
    queryFn: () => api<JobDetail>("GET", `/jobs/${id}`),
  });
  const act = useAction((action: "retry" | "cancel") => api("POST", `/jobs/${id}/${action}`));
  return (
    <Modal wide title="Job details" onClose={onClose}>
      <Loaded query={job}>
        {(data) => {
          const facts: [string, string | null][] = [
            ["Project", data.project_name],
            ["Video", data.source_title],
            ["Tool or model", data.model_used],
            ["Queue", data.queue],
            ["Worker", data.worker_name],
            ["Retries", `${data.retry_count} of ${data.max_retries}`],
            ["Cost", `$${Number(data.estimated_cost_usd).toFixed(4)}`],
            ["Created", formatDate(data.created_at)],
            ["Finished", data.finished_at && formatDate(data.finished_at)],
          ];
          const running = data.status === "pending" || data.status === "processing";
          return (
            <div className="space-y-5 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <h3 className="text-base font-medium">{stepName(data.worker_type)}</h3>
                  <Status value={data.status} />
                </div>
                <div className="flex gap-2">
                  {data.source_id && (
                    <Link
                      href={`/sources/${data.source_id}`}
                      className="self-center px-2 text-accent"
                    >
                      Open video
                    </Link>
                  )}
                  {can.edit && running && (
                    <Button
                      kind="danger"
                      disabled={act.isPending}
                      onClick={() => act.mutate("cancel")}
                    >
                      Cancel job
                    </Button>
                  )}
                  {can.edit && !running && data.status !== "completed" && (
                    <Button
                      kind="primary"
                      disabled={act.isPending}
                      onClick={() => act.mutate("retry")}
                    >
                      Run again
                    </Button>
                  )}
                </div>
              </div>
              <ErrorNote error={act.error ?? (running ? null : data.error_message)} />
              {data.status === "processing" && (
                <Progress value={data.progress} label="Job progress" />
              )}
              <dl className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-1">
                {facts.map(
                  ([label, value]) =>
                    value && (
                      <div key={label} className="contents">
                        <dt className="text-muted">{label}</dt>
                        <dd className="break-words">{value}</dd>
                      </div>
                    ),
                )}
              </dl>
              {data.attempts.length > 0 && (
                <div>
                  <h4 className="mb-2 font-medium">Attempts</h4>
                  <ol className="space-y-2">
                    {data.attempts.map((attempt) => (
                      <li key={attempt.attempt_no} className="rounded-md border border-line p-3">
                        <p>
                          {attempt.attempt_no}. {attempt.outcome ?? "running"}
                          {attempt.duration_ms != null && ` in ${formatElapsed(attempt.duration_ms)}`}
                          <span className="text-muted">, {formatDate(attempt.created_at)}</span>
                        </p>
                        {attempt.error_log && (
                          <pre className="mt-2 max-h-52 overflow-auto rounded bg-ink p-3 text-xs whitespace-pre-wrap">
                            {attempt.error_log}
                          </pre>
                        )}
                      </li>
                    ))}
                  </ol>
                </div>
              )}
              {data.result && (
                <details>
                  <summary className="cursor-pointer text-muted">Result data</summary>
                  <pre className="mt-2 max-h-60 overflow-auto rounded bg-ink p-3 text-xs">
                    {JSON.stringify(data.result, null, 2)}
                  </pre>
                </details>
              )}
            </div>
          );
        }}
      </Loaded>
    </Modal>
  );
}
