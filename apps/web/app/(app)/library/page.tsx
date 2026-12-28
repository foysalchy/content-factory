"use client";

import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { languageName } from "@/components/language";
import { Button, Empty, Loaded, PageHead, Status } from "@/components/ui";
import { formatBytes, formatDate, formatDuration } from "@/lib/format";
import type { LibraryItem } from "@/lib/types";
import { usePages } from "@/lib/use-pages";

export default function LibraryPage() {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [kind, setKind] = useState("");
  const q = useDeferredValue(search.trim());
  const videos = usePages<LibraryItem>("sources", "/sources", { q, status, kind });
  const filtered = Boolean(q || status || kind);
  return (
    <>
      <PageHead title="Video library" />
      <div className="mb-4 grid gap-2 sm:grid-cols-[1fr_10rem_10rem]">
        <input
          type="search"
          aria-label="Search videos"
          placeholder="Search by title, project or file name"
          className="field"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select
          aria-label="Type"
          className="field"
          value={kind}
          onChange={(e) => setKind(e.target.value)}
        >
          <option value="">All types</option>
          <option value="movie">Movies</option>
          <option value="anime">Anime</option>
        </select>
        <select
          aria-label="Status"
          className="field"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="">All statuses</option>
          <option value="ready">Ready</option>
          <option value="processing">Working</option>
          <option value="failed">Failed</option>
        </select>
      </div>
      <Loaded query={videos}>
        {(items) =>
          items.length ? (
            <div className="overflow-x-auto rounded-lg border border-line bg-panel">
              <table className="w-full min-w-3xl text-left text-sm">
                <thead className="border-b border-line text-xs text-muted">
                  <tr>
                    {["Video", "Project", "Length", "Size", "Language", "Added", "Status"].map(
                      (name) => (
                        <th key={name} className="px-4 py-2.5 font-medium">
                          {name}
                        </th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {items.map((v) => (
                    <tr key={v.id}>
                      <td className="max-w-64 px-4 py-2.5">
                        <Link
                          href={`/sources/${v.id}`}
                          className="block truncate font-medium hover:text-accent"
                          title={v.title}
                        >
                          {v.title}
                        </Link>
                      </td>
                      <td className="px-4 py-2.5">
                        <Link href={`/projects/${v.project_id}`} className="hover:text-accent">
                          {v.project_name}
                        </Link>
                        {v.season_number != null && (
                          <span className="text-muted">
                            {" "}
                            S{v.season_number} E{v.episode_no}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-2.5 tabular-nums">{formatDuration(v.duration_ms)}</td>
                      <td className="px-4 py-2.5 whitespace-nowrap tabular-nums">
                        {formatBytes(v.bytes)}
                      </td>
                      <td className="px-4 py-2.5">{languageName(v.language)}</td>
                      <td className="px-4 py-2.5 whitespace-nowrap">{formatDate(v.created_at)}</td>
                      <td className="px-4 py-2.5">
                        <Status value={v.status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {videos.more && (
                <div className="border-t border-line p-3">
                  <Button onClick={videos.more} disabled={videos.loadingMore}>
                    Show more
                  </Button>
                </div>
              )}
            </div>
          ) : (
            <Empty title={filtered ? "No video matches" : "No videos yet"}>
              {!filtered && (
                <Link href="/projects" className="text-accent">
                  Open a project to add one
                </Link>
              )}
            </Empty>
          )
        }
      </Loaded>
    </>
  );
}
