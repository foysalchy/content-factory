"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { JobRows } from "@/components/jobs";
import { languageName, LanguageSelect } from "@/components/language";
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
} from "@/components/ui";
import { api } from "@/lib/api";
import { formatBytes, formatDuration } from "@/lib/format";
import { useAction, useCan } from "@/lib/hooks";
import type { Run, SourceDetail, Track } from "@/lib/types";

export default function SourcePage() {
  const { id } = useParams<{ id: string }>();
  const source = useQuery({
    queryKey: ["source", id],
    queryFn: () => api<SourceDetail>("GET", `/sources/${id}`),
  });
  return <Loaded query={source}>{(data) => <SourceView source={data} />}</Loaded>;
}

function SourceView({ source }: { source: SourceDetail }) {
  const can = useCan();
  const router = useRouter();
  const [dialog, setDialog] = useState<"rights" | "edit" | "delete" | null>(null);
  const close = () => setDialog(null);
  const path = `/sources/${source.id}`;
  const runs = useQuery({
    queryKey: ["source", source.id, "runs"],
    queryFn: () => api<Run[]>("GET", `${path}/runs`),
  });
  const remove = useAction(
    () => api("DELETE", path),
    () => router.replace(`/projects/${source.project_id}`),
  );
  const clearRights = useAction(() => api("DELETE", `${path}/rights`));

  const place =
    source.season_number != null
      ? `Season ${source.season_number}, episode ${source.episode_no}`
      : "Movie";
  const info = source.media_info;
  const facts: [string, string][] = [
    ["File", source.filename],
    ["Size", formatBytes(source.bytes)],
    ["Length", formatDuration(source.duration_ms)],
    ["Resolution", source.width ? `${source.width} × ${source.height}` : "–"],
    ["Frame rate", source.fps ? `${source.fps} fps` : "–"],
    ["Video format", info.video_codec ?? "–"],
    ["Language", languageName(source.language)],
    ["Audio", tracks(info.audio)],
    ["Subtitles", tracks(info.subtitles)],
    ["SHA-256", source.sha256 ?? "Not checked yet"],
  ];

  return (
    <>
      <PageHead
        title={source.title}
        above={
          <>
            <Link href={`/projects/${source.project_id}`} className="hover:text-text">
              {source.project_name}
            </Link>{" "}
            / {place}
          </>
        }
      >
        {can.edit && <Button onClick={() => setDialog("edit")}>Edit</Button>}
        {can.own && (
          <Button kind="danger" onClick={() => setDialog("delete")}>
            Delete
          </Button>
        )}
      </PageHead>
      <div className="grid gap-6 lg:grid-cols-[1fr_22rem] lg:items-start">
        <div className="space-y-6">
          <Player source={source} />
          <Panel title="Details">
            <dl className="grid grid-cols-[7rem_1fr] gap-x-4 gap-y-1.5 text-sm">
              {facts.map(([label, value]) => (
                <div key={label} className="contents">
                  <dt className="text-muted">{label}</dt>
                  <dd className="break-all">{value}</dd>
                </div>
              ))}
            </dl>
          </Panel>
        </div>
        <div className="space-y-6">
          <Panel title="Processing" actions={<Status value={source.status} />}>
            <Loaded query={runs}>
              {(items) =>
                items.length ? (
                  <JobRows jobs={items.flatMap((run) => run.jobs)} />
                ) : (
                  <p className="text-sm text-muted">No jobs.</p>
                )
              }
            </Loaded>
          </Panel>
          <Panel
            title="Permission"
            actions={
              can.edit && (
                <>
                  {source.rights.scope === "source" && (
                    <Button
                      small
                      kind="quiet"
                      disabled={clearRights.isPending}
                      onClick={() => clearRights.mutate(undefined)}
                    >
                      Remove
                    </Button>
                  )}
                  <Button small onClick={() => setDialog("rights")}>
                    Change for this video
                  </Button>
                </>
              )
            }
          >
            <RightsSummary state={source.rights} />
            {source.rights.scope && source.rights.scope !== "source" && (
              <p className="mt-3 text-xs text-muted">From the {source.rights.scope}.</p>
            )}
          </Panel>
        </div>
      </div>
      {dialog === "rights" && (
        <RightsForm
          title="Permission for this video"
          path={`${path}/rights`}
          state={source.rights}
          onClose={close}
        />
      )}
      {dialog === "edit" && <EditSource source={source} onClose={close} />}
      {dialog === "delete" && (
        <Confirm
          title="Delete video"
          action="Delete video"
          onClose={close}
          onConfirm={() => remove.mutate(undefined)}
          pending={remove.isPending}
          error={remove.error}
        >
          <p>
            Delete “{source.title}” ({formatBytes(source.bytes)}) from Content Factory? The stored
            original is lost. The file you uploaded it from stays where it is.
          </p>
        </Confirm>
      )}
    </>
  );
}

function tracks(list: Track[] | undefined): string {
  if (!list?.length) return "None";
  return list
    .map((t) => [languageName(t.language), t.codec && `(${t.codec})`].filter(Boolean).join(" "))
    .join(", ");
}

function Player({ source }: { source: SourceDetail }) {
  const [failed, setFailed] = useState(false);
  const video = useQuery({
    queryKey: ["video", source.id],
    queryFn: () => api<{ url: string }>("GET", `/sources/${source.id}/video`),
    // A new address would restart playback, so keep it until shortly before it expires.
    staleTime: 5 * 3600_000,
    refetchOnWindowFocus: false,
  });
  return (
    <div className="overflow-hidden rounded-lg border border-line bg-black">
      {failed ? (
        <p className="grid aspect-video place-items-center p-6 text-center text-sm text-muted">
          This browser cannot play the original format. The video itself is fine if the checks show
          Completed.
        </p>
      ) : (
        <video
          key={source.id}
          controls
          preload="metadata"
          src={video.data?.url}
          poster={source.poster_url ?? undefined}
          onError={() => setFailed(true)}
          className="aspect-video w-full"
        />
      )}
    </div>
  );
}

function EditSource({ source, onClose }: { source: SourceDetail; onClose: () => void }) {
  const episode = source.episode_no != null;
  const save = useAction(
    (form: FormData) =>
      api("PATCH", `/sources/${source.id}`, {
        title: form.get("title"),
        language: form.get("language") || null,
        ...(episode && { episode_no: Number(form.get("episode")) }),
      }),
    onClose,
  );
  return (
    <Modal title="Edit video" onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          save.mutate(new FormData(event.currentTarget));
        }}
      >
        <Field label="Title">
          <input
            name="title"
            className="field"
            required
            maxLength={200}
            defaultValue={source.title}
          />
        </Field>
        {episode && (
          <Field label="Episode number">
            <input
              name="episode"
              type="number"
              min={0}
              max={9999}
              required
              className="field"
              defaultValue={source.episode_no!}
            />
          </Field>
        )}
        <Field label="Spoken language">
          <LanguageSelect name="language" value={source.language} optional />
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
