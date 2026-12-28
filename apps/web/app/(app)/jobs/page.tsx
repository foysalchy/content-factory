"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { JobRows } from "@/components/jobs";
import { Button, Empty, Loaded, PageHead, Panel } from "@/components/ui";
import type { JobListItem } from "@/lib/types";
import { usePages } from "@/lib/use-pages";

const FILTERS = [
  ["", "All"],
  ["pending,processing", "In progress"],
  ["needs_review", "Needs review"],
  ["failed", "Failed"],
  ["completed", "Completed"],
  ["cancelled", "Cancelled"],
];

export default function JobsPage() {
  return (
    <Suspense>
      <Jobs />
    </Suspense>
  );
}

function Jobs() {
  const status = useSearchParams().get("status") ?? "";
  const router = useRouter();
  const jobs = usePages<JobListItem>("jobs", "/jobs", { status });
  return (
    <>
      <PageHead title="Jobs" />
      <div role="group" aria-label="Show jobs" className="mb-4 flex flex-wrap gap-2">
        {FILTERS.map(([value, label]) => (
          <Button
            key={label}
            small
            aria-pressed={status === value}
            className={status === value ? "border-accent text-accent" : ""}
            onClick={() => router.replace(value ? `/jobs?status=${value}` : "/jobs")}
          >
            {label}
          </Button>
        ))}
      </div>
      <Loaded query={jobs}>
        {(items) =>
          items.length ? (
            <Panel>
              <JobRows jobs={items} />
              {jobs.more && (
                <Button className="mt-3" onClick={jobs.more} disabled={jobs.loadingMore}>
                  Show more
                </Button>
              )}
            </Panel>
          ) : (
            <Empty title="No jobs here">Jobs start by themselves when you upload a video.</Empty>
          )
        }
      </Loaded>
    </>
  );
}
