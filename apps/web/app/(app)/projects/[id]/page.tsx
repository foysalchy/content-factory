"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";
import { AddVideos, VIDEO_FILES } from "@/components/add-videos";
import { LanguageSelect } from "@/components/language";
import { RightsForm, RightsSummary } from "@/components/rights";
import {
  Button,
  Confirm,
  ErrorNote,
  Field,
  Loaded,
  Modal,
  PageHead,
  Panel,
  Status,
  Tag,
} from "@/components/ui";
import { api } from "@/lib/api";
import { formatBytes, formatDuration } from "@/lib/format";
import { useAction, useCan } from "@/lib/hooks";
import type { ProjectDetail, Season, Source, Upload } from "@/lib/types";
import { uploads, useUploads } from "@/lib/uploads";

type Dialog =
  | { kind: "add"; season?: Season }
  | { kind: "rights"; season?: Season }
  | { kind: "edit" | "delete" | "season" };

export default function ProjectPage() {
  const { id } = useParams<{ id: string }>();
  const project = useQuery({
    queryKey: ["project", id],
    queryFn: () => api<ProjectDetail>("GET", `/projects/${id}`),
  });
  return <Loaded query={project}>{(data) => <ProjectView project={data} />}</Loaded>;
}

function ProjectView({ project }: { project: ProjectDetail }) {
  const can = useCan();
  const router = useRouter();
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const close = () => setDialog(null);
  const path = `/projects/${project.id}`;
  const active = project.status === "active";
  const archive = useAction(() =>
    api("PATCH", path, { status: active ? "archived" : "active" }),
  );
  const remove = useAction(
    () => api("DELETE", path),
    () => router.replace("/projects"),
  );
  const clearRights = useAction((seasonId: string) => api("DELETE", `/seasons/${seasonId}/rights`));
  const removeSeason = useAction((seasonId: string) => api("DELETE", `/seasons/${seasonId}`));

  return (
    <>
      <PageHead
        title={project.name}
        above={
          <>
            <Link href="/projects" className="hover:text-text">
              Projects
            </Link>{" "}
            / <span className="capitalize">{project.kind}</span>
          </>
        }
      >
        {can.edit && (
          <>
            <Button onClick={() => setDialog({ kind: "edit" })}>Edit</Button>
            <Button onClick={() => archive.mutate(undefined)} disabled={archive.isPending}>
              {active ? "Archive" : "Restore"}
            </Button>
            {project.sources.length === 0 && (
              <Button kind="danger" onClick={() => setDialog({ kind: "delete" })}>
                Delete
              </Button>
            )}
            {active && project.rights.can_process && (
              <Button kind="primary" onClick={() => setDialog({ kind: "add" })}>
                {project.kind === "anime" ? "Add episodes" : "Add video"}
              </Button>
            )}
          </>
        )}
      </PageHead>

      <div className="space-y-6">
        {project.description && (
          <p className="max-w-prose text-sm whitespace-pre-wrap text-muted">
            {project.description}
          </p>
        )}
        <ErrorNote error={archive.error ?? removeSeason.error ?? clearRights.error} />
        <Panel
          title="Permission"
          actions={
            can.edit && (
              <Button
                small
                kind={project.rights.can_process ? "plain" : "primary"}
                onClick={() => setDialog({ kind: "rights" })}
              >
                {project.rights.rights ? "Change" : "Add permission details"}
              </Button>
            )
          }
        >
          {project.rights.rights ? (
            <RightsSummary state={project.rights} />
          ) : (
            <p className="text-sm">
              Add the permission details first. Uploading opens after that, so that only videos you
              may use are stored.
            </p>
          )}
        </Panel>

        {can.edit && <Unfinished projectId={project.id} seasons={project.seasons} />}

        {project.kind === "movie" ? (
          <Panel title="Videos">
            <Videos sources={project.sources} />
          </Panel>
        ) : (
          <>
            {project.seasons.map((season) => {
              const episodes = project.sources.filter((s) => s.season_id === season.id);
              const own = season.rights.scope === "season";
              return (
                <Panel
                  key={season.id}
                  title={`Season ${season.number}${season.title ? `: ${season.title}` : ""}`}
                  actions={
                    can.edit && (
                      <>
                        {episodes.length === 0 && (
                          <Button
                            small
                            kind="quiet"
                            disabled={removeSeason.isPending}
                            onClick={() => removeSeason.mutate(season.id)}
                          >
                            Delete season
                          </Button>
                        )}
                        {own && (
                          <Button
                            small
                            kind="quiet"
                            disabled={clearRights.isPending}
                            onClick={() => clearRights.mutate(season.id)}
                          >
                            Use project permission
                          </Button>
                        )}
                        <Button small onClick={() => setDialog({ kind: "rights", season })}>
                          Permission
                        </Button>
                        {active && season.rights.can_process && (
                          <Button small onClick={() => setDialog({ kind: "add", season })}>
                            Add episodes
                          </Button>
                        )}
                      </>
                    )
                  }
                >
                  {own && (
                    <p className="mb-3 flex flex-wrap items-center gap-2 text-sm">
                      <Tag tone={season.rights.can_publish ? "good" : "warn"}>
                        This season has its own permission
                      </Tag>
                      <span className="text-muted">{season.rights.problem}</span>
                    </p>
                  )}
                  <Videos sources={episodes} />
                </Panel>
              );
            })}
            {can.edit && <Button onClick={() => setDialog({ kind: "season" })}>Add season</Button>}
          </>
        )}
      </div>

      {dialog?.kind === "add" && (
        <AddVideos project={project} season={dialog.season} onClose={close} />
      )}
      {dialog?.kind === "rights" && (
        <RightsForm
          title={dialog.season ? `Permission for season ${dialog.season.number}` : "Permission"}
          path={dialog.season ? `/seasons/${dialog.season.id}/rights` : `${path}/rights`}
          state={dialog.season?.rights ?? project.rights}
          onClose={close}
        />
      )}
      {dialog?.kind === "season" && <NewSeason project={project} onClose={close} />}
      {dialog?.kind === "edit" && <EditProject project={project} onClose={close} />}
      {dialog?.kind === "delete" && (
        <Confirm
          title="Delete project"
          action="Delete project"
          onClose={close}
          onConfirm={() => remove.mutate(undefined)}
          pending={remove.isPending}
          error={remove.error}
        >
          <p>Delete “{project.name}”? This cannot be undone.</p>
        </Confirm>
      )}
    </>
  );
}

function Videos({ sources }: { sources: Source[] }) {
  if (!sources.length) return <p className="text-sm text-muted">No videos yet.</p>;
  return (
    <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {sources.map((source) => (
        <li key={source.id}>
          <Link href={`/sources/${source.id}`} className="group block">
            <Poster source={source} />
            <p className="mt-2 text-sm font-medium break-words group-hover:text-accent">
              {source.episode_no != null && `${source.episode_no}. `}
              {source.title}
            </p>
            <p className="mt-1 flex items-center gap-2 text-xs text-muted">
              {source.status === "ready" ? (
                `${formatDuration(source.duration_ms)}, ${formatBytes(source.bytes)}`
              ) : (
                <Status value={source.status} />
              )}
            </p>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function Poster({ source }: { source: Source }) {
  return (
    <div className="grid aspect-video place-items-center overflow-hidden rounded-md bg-ink text-xs text-muted">
      {source.poster_url ? (
        // The address is signed and short-lived, so image optimization cannot cache it.
        // eslint-disable-next-line @next/next/no-img-element
        <img src={source.poster_url} alt="" className="size-full object-contain" loading="lazy" />
      ) : (
        "No preview yet"
      )}
    </div>
  );
}

/** Uploads that stopped when the browser closed. Choosing the same file continues them. */
function Unfinished({ projectId, seasons }: { projectId: string; seasons: Season[] }) {
  const local = useUploads();
  const picker = useRef<HTMLInputElement>(null);
  const [chosen, setChosen] = useState<Upload | null>(null);
  const [wrongFile, setWrongFile] = useState<string | null>(null);
  const open = useQuery({
    queryKey: ["uploads", projectId],
    queryFn: () => api<Upload[]>("GET", `/projects/${projectId}/uploads`),
  });
  const cancel = useAction((id: string) => api("DELETE", `/uploads/${id}`));
  // Uploads running in this tab are already shown in the upload tray.
  const names = new Set(
    local
      .filter((i) => i.projectId === projectId && i.phase !== "done")
      .map((i) => `${i.name}:${i.size}`),
  );
  const items = (open.data ?? []).filter((u) => !names.has(`${u.filename}:${u.bytes}`));
  if (!items.length) return null;

  function resume(file: File | undefined) {
    if (!file || !chosen) return;
    if (file.name !== chosen.filename || file.size !== chosen.bytes) {
      setWrongFile(`Choose the same file again: ${chosen.filename}`);
      return;
    }
    setWrongFile(null);
    uploads.add(file, {
      projectId,
      title: chosen.title,
      seasonId: chosen.season_id ?? undefined,
      episodeNo: chosen.episode_no ?? undefined,
    });
  }

  return (
    <Panel title="Unfinished uploads">
      <input
        ref={picker}
        type="file"
        accept={VIDEO_FILES}
        hidden
        data-testid="resume-file"
        onChange={(e) => {
          resume(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      <p className="mb-2 text-sm text-muted">
        Choose the same file again to continue from where it stopped.
      </p>
      <ErrorNote error={wrongFile ?? cancel.error} />
      <ul className="divide-y divide-line text-sm">
        {items.map((upload) => {
          const season = seasons.find((s) => s.id === upload.season_id);
          return (
            <li key={upload.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="min-w-0 break-words">
                {upload.filename}{" "}
                <span className="text-muted">
                  ({formatBytes(upload.bytes)}
                  {season && `, season ${season.number} episode ${upload.episode_no}`})
                </span>
              </span>
              <span className="flex gap-2">
                <Button
                  small
                  onClick={() => {
                    setChosen(upload);
                    picker.current?.click();
                  }}
                >
                  Choose file
                </Button>
                <Button
                  small
                  kind="quiet"
                  disabled={cancel.isPending}
                  onClick={() => cancel.mutate(upload.id)}
                >
                  Discard
                </Button>
              </span>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

function NewSeason({ project, onClose }: { project: ProjectDetail; onClose: () => void }) {
  const next = Math.max(0, ...project.seasons.map((s) => s.number)) + 1;
  const create = useAction(
    (form: FormData) =>
      api("POST", `/projects/${project.id}/seasons`, {
        number: Number(form.get("number")),
        title: form.get("title"),
      }),
    onClose,
  );
  return (
    <Modal title="Add season" onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          create.mutate(new FormData(event.currentTarget));
        }}
      >
        <Field label="Season number" hint="Use 0 for specials.">
          <input
            name="number"
            type="number"
            min={0}
            max={999}
            defaultValue={next}
            required
            className="field"
          />
        </Field>
        <Field label="Title (optional)">
          <input name="title" className="field" maxLength={200} />
        </Field>
        <ErrorNote error={create.error} />
        <div className="flex justify-end">
          <Button type="submit" kind="primary" disabled={create.isPending}>
            Add season
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function EditProject({ project, onClose }: { project: ProjectDetail; onClose: () => void }) {
  const save = useAction(
    (form: FormData) =>
      api("PATCH", `/projects/${project.id}`, {
        name: form.get("name"),
        description: form.get("description"),
        source_language: form.get("source_language") || null,
        target_language: form.get("target_language"),
      }),
    onClose,
  );
  return (
    <Modal title="Edit project" onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        <Field label="Name">
          <input
            name="name"
            className="field"
            required
            maxLength={200}
            defaultValue={project.name}
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Spoken language">
            <LanguageSelect name="source_language" value={project.source_language} optional />
          </Field>
          <Field label="Translate to">
            <LanguageSelect name="target_language" value={project.target_language} />
          </Field>
        </div>
        <Field label="Notes">
          <textarea
            name="description"
            rows={3}
            className="field"
            maxLength={5000}
            defaultValue={project.description}
          />
        </Field>
        <ErrorNote error={save.error} />
        <div className="flex justify-end">
          <Button type="submit" kind="primary" disabled={save.isPending}>
            Save
          </Button>
        </div>
      </form>
    </Modal>
  );
}
