"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { JobRows } from "@/components/jobs";
import { Empty, LinkButton, Loaded, PageHead, Panel, Progress } from "@/components/ui";
import { api } from "@/lib/api";
import { formatBytes } from "@/lib/format";
import { useCan, useMe } from "@/lib/hooks";
import type { Dashboard, JobListItem, Page } from "@/lib/types";

export default function DashboardPage() {
  const can = useCan();
  const dashboard = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api<Dashboard>("GET", "/dashboard"),
    refetchInterval: 15_000,
  });
  const jobs = useQuery({
    queryKey: ["jobs", "recent"],
    queryFn: () => api<Page<JobListItem>>("GET", "/jobs?limit=8"),
  });
  return (
    <>
      <PageHead title="Dashboard">
        {can.edit && (
          <LinkButton href="/projects?new=1" kind="primary">
            New project
          </LinkButton>
        )}
      </PageHead>
      <Loaded query={dashboard}>
        {(data) => (
          <div className="space-y-6">
            <Attention data={data} />
            <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line lg:grid-cols-4">
              <Figure label="Projects" value={data.projects} href="/projects" />
              <Figure
                label="Videos"
                value={data.videos}
                note={formatBytes(data.video_bytes)}
                href="/library"
              />
              <Figure
                label="Jobs in progress"
                value={(data.jobs.processing ?? 0) + (data.jobs.pending ?? 0)}
                href="/jobs?status=pending,processing"
              />
              <Figure
                label="Failed jobs"
                value={data.jobs.failed ?? 0}
                href="/jobs?status=failed"
              />
            </dl>
            <div className="grid gap-6 lg:grid-cols-[1fr_18rem] lg:items-start">
              <Panel title="Latest jobs">
                <Loaded query={jobs}>
                  {(page) =>
                    page.items.length ? (
                      <JobRows jobs={page.items} />
                    ) : (
                      <Empty title="No jobs yet">
                        Jobs start by themselves when you upload a video.
                      </Empty>
                    )
                  }
                </Loaded>
              </Panel>
              {data.disk && (
                <Panel title="Storage drive">
                  <div className="space-y-2 text-sm">
                    <Progress
                      label="Used space on the storage drive"
                      value={100 - (100 * data.disk.free_bytes) / data.disk.total_bytes}
                    />
                    <p>{formatBytes(data.disk.free_bytes)} free</p>
                    <p className="text-muted">of {formatBytes(data.disk.total_bytes)}</p>
                  </div>
                </Panel>
              )}
            </div>
          </div>
        )}
      </Loaded>
    </>
  );
}

function Figure({
  label,
  value,
  note,
  href,
}: {
  label: string;
  value: number;
  note?: string;
  href: string;
}) {
  return (
    <Link href={href} className="block bg-panel p-4 hover:bg-raised">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums">
        {value}
        {note && <span className="ml-2 text-sm font-normal text-muted">{note}</span>}
      </dd>
    </Link>
  );
}

function Attention({ data }: { data: Dashboard }) {
  const admin = useMe().data?.is_platform_admin;
  const notes: [string, string][] = [];
  if (!data.workers_online)
    notes.push(["No worker is running, so jobs are waiting.", admin ? "/workers" : "/jobs"]);
  if (data.disk?.low)
    notes.push([
      `The storage drive has only ${formatBytes(data.disk.free_bytes)} left.`,
      "/library",
    ]);
  if (data.projects_without_rights)
    notes.push([
      `Projects that need permission details: ${data.projects_without_rights}`,
      "/projects",
    ]);
  if (data.unfinished_uploads)
    notes.push([`Unfinished uploads: ${data.unfinished_uploads}`, "/projects"]);
  if (!notes.length) return null;
  return (
    <ul className="divide-y divide-accent/20 rounded-lg border border-accent/40 bg-accent/10 text-sm">
      {notes.map(([text, href]) => (
        <li key={text}>
          <Link href={href} className="block px-4 py-2.5 hover:underline">
            {text}
          </Link>
        </li>
      ))}
    </ul>
  );
}
