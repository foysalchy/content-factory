"use client";

import { useRef, useState } from "react";
import { api } from "@/lib/api";
import { guessEpisode } from "@/lib/episodes";
import { formatBytes } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import type { ProjectDetail, Season } from "@/lib/types";
import { uploads } from "@/lib/uploads";
import { Button, ErrorNote, Modal } from "./ui";

interface Row {
  file: File;
  title: string;
  season: string;
  episode: string;
}

export const VIDEO_FILES = ".mp4,.m4v,.mkv,.mov";

/** Choose files, check the guessed names and episode numbers, then start uploading. */
export function AddVideos({
  project,
  season,
  onClose,
}: {
  project: ProjectDetail;
  season?: Season;
  onClose: () => void;
}) {
  const anime = project.kind === "anime";
  const picker = useRef<HTMLInputElement>(null);
  const [rows, setRows] = useState<Row[]>([]);

  function choose(files: FileList | null) {
    const added = Array.from(files ?? []).map((file): Row => {
      const guess = guessEpisode(file.name);
      return {
        file,
        title: guess.title,
        season: String(season?.number ?? guess.season ?? project.seasons[0]?.number ?? 1),
        episode: guess.episode === null ? "" : String(guess.episode),
      };
    });
    setRows((old) =>
      [...old, ...added].sort((a, b) =>
        a.file.name.localeCompare(b.file.name, undefined, { numeric: true }),
      ),
    );
  }

  const taken = new Set(
    project.sources.map((s) => {
      const number = project.seasons.find((x) => x.id === s.season_id)?.number;
      return `${number}:${s.episode_no}`;
    }),
  );
  function problem(row: Row): string | null {
    if (!row.title.trim()) return "Write a title";
    if (!anime) return null;
    if (row.season === "" || row.episode === "") return "Set the season and episode";
    const place = (r: Row) => `${Number(r.season)}:${Number(r.episode)}`;
    if (taken.has(place(row))) return "This episode already has a video";
    if (rows.some((other) => other !== row && place(other) === place(row)))
      return "Two files have this episode number";
    return null;
  }
  const change = (index: number, value: Partial<Row>) =>
    setRows((old) => old.map((row, i) => (i === index ? { ...row, ...value } : row)));

  const start = useAction(async () => {
    const seasons = new Map(project.seasons.map((s) => [s.number, s.id]));
    for (const row of rows) {
      const number = Number(row.season);
      if (anime && !seasons.has(number)) {
        const path = `/projects/${project.id}/seasons`;
        seasons.set(number, (await api<Season>("POST", path, { number })).id);
      }
    }
    for (const row of rows) {
      uploads.add(row.file, {
        projectId: project.id,
        title: row.title.trim(),
        ...(anime && { seasonId: seasons.get(Number(row.season)), episodeNo: Number(row.episode) }),
      });
    }
  }, onClose);

  const known = new Set(project.seasons.map((s) => s.number));
  const newSeasons = anime
    ? [...new Set(rows.filter((r) => r.season !== "").map((r) => Number(r.season)))].filter(
        (n) => !known.has(n),
      )
    : [];

  return (
    <Modal
      wide
      onClose={onClose}
      title={season ? `Add episodes to season ${season.number}` : anime ? "Add episodes" : "Add video"}
    >
      <div className="space-y-4">
        <input
          ref={picker}
          type="file"
          multiple
          accept={VIDEO_FILES}
          hidden
          data-testid="video-files"
          onChange={(e) => {
            choose(e.target.files);
            e.target.value = "";
          }}
        />
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            choose(e.dataTransfer.files);
          }}
          className="rounded-lg border border-dashed border-line px-6 py-8 text-center"
        >
          <Button kind={rows.length ? "plain" : "primary"} onClick={() => picker.current?.click()}>
            {rows.length ? "Choose more files" : "Choose files"}
          </Button>
          <p className="mt-2 text-sm text-muted">
            Or drop them here. MP4, MKV or MOV, up to 20 GB each.
          </p>
        </div>

        {rows.length > 0 && (
          <ul className="max-h-[45vh] divide-y divide-line overflow-y-auto">
            {rows.map((row, i) => (
              <li key={i} className="grid gap-2 py-3 sm:grid-cols-[1fr_auto_auto] sm:items-end">
                <label className="min-w-0 text-xs text-muted">
                  <span className="block truncate" title={row.file.name}>
                    {row.file.name} ({formatBytes(row.file.size)})
                  </span>
                  <input
                    aria-label={`Title of ${row.file.name}`}
                    className="field mt-1"
                    value={row.title}
                    maxLength={200}
                    onChange={(e) => change(i, { title: e.target.value })}
                  />
                </label>
                {anime && (
                  <div className="flex gap-2">
                    {(["season", "episode"] as const).map((key) => (
                      <label key={key} className="w-20 text-xs text-muted capitalize">
                        {key}
                        <input
                          type="number"
                          min={0}
                          max={key === "season" ? 999 : 9999}
                          className="field mt-1"
                          value={row[key]}
                          onChange={(e) => change(i, { [key]: e.target.value })}
                        />
                      </label>
                    ))}
                  </div>
                )}
                <Button
                  kind="quiet"
                  small
                  aria-label={`Remove ${row.file.name}`}
                  onClick={() => setRows((old) => old.filter((_, n) => n !== i))}
                >
                  Remove
                </Button>
                {problem(row) && <p className="text-xs text-bad">{problem(row)}</p>}
              </li>
            ))}
          </ul>
        )}
        {newSeasons.length > 0 && (
          <p className="text-sm text-muted">
            Season {newSeasons.join(", ")} will be created automatically.
          </p>
        )}
        <ErrorNote error={start.error} />
        <div className="flex justify-end">
          <Button
            kind="primary"
            disabled={!rows.length || rows.some(problem) || start.isPending}
            onClick={() => start.mutate(undefined)}
          >
            {rows.length > 1 ? `Upload ${rows.length} videos` : "Upload video"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
