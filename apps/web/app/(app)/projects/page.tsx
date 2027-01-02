"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import { LanguageSelect } from "@/components/language";
import { Button, Empty, ErrorNote, Field, Loaded, Modal, PageHead, Tag } from "@/components/ui";
import { api } from "@/lib/api";
import { formatBytes } from "@/lib/format";
import { useAction, useCan } from "@/lib/hooks";
import type { Project, ProjectSummary } from "@/lib/types";
import { usePages } from "@/lib/use-pages";

export default function ProjectsPage() {
  return (
    <Suspense>
      <Projects />
    </Suspense>
  );
}

function Projects() {
  const can = useCan();
  const router = useRouter();
  const creating = useSearchParams().get("new") === "1";
  const [status, setStatus] = useState<"active" | "archived">("active");
  const projects = usePages<ProjectSummary>("projects", "/projects", { status });
  return (
    <>
      <PageHead title={status === "active" ? "Projects" : "Archived projects"}>
        <Button onClick={() => setStatus(status === "active" ? "archived" : "active")}>
          {status === "active" ? "Show archived" : "Show active"}
        </Button>
        {can.edit && (
          <Button kind="primary" onClick={() => router.replace("/projects?new=1")}>
            New project
          </Button>
        )}
      </PageHead>
      <Loaded query={projects}>
        {(items) =>
          items.length ? (
            <>
              <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {items.map((project) => (
                  <li key={project.id}>
                    <Link
                      href={`/projects/${project.id}`}
                      className="block h-full rounded-lg border border-line bg-panel p-4 hover:border-muted"
                    >
                      <p className="text-xs text-muted capitalize">{project.kind}</p>
                      <p className="mt-1 text-lg font-medium break-words">{project.name}</p>
                      <p className="mt-3 text-sm text-muted">
                        {project.video_count === 1 ? "1 video" : `${project.video_count} videos`}
                        {project.video_count > 0 && `, ${formatBytes(project.total_bytes)}`}
                      </p>
                      {!project.rights_ok && (
                        <p className="mt-3">
                          <Tag tone="warn">Permission needed</Tag>
                        </p>
                      )}
                    </Link>
                  </li>
                ))}
              </ul>
              {projects.more && (
                <Button className="mt-4" onClick={projects.more} disabled={projects.loadingMore}>
                  Show more
                </Button>
              )}
            </>
          ) : (
            <Empty title={status === "active" ? "No projects yet" : "Nothing is archived"}>
              {status === "active" && "A project is one movie, or one anime with its seasons."}
            </Empty>
          )
        }
      </Loaded>
      {creating && can.edit && <NewProject onClose={() => router.replace("/projects")} />}
    </>
  );
}

function NewProject({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const create = useAction(
    (form: FormData) =>
      api<Project>("POST", "/projects", {
        name: form.get("name"),
        kind: form.get("kind"),
        description: form.get("description"),
        source_language: form.get("source_language") || null,
        target_language: form.get("target_language"),
      }),
    (project) => router.push(`/projects/${project.id}`),
  );
  return (
    <Modal title="New project" onClose={onClose}>
      <form
        className="space-y-4"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          create.mutate(new FormData(event.currentTarget));
        }}
      >
        <fieldset className="grid grid-cols-2 gap-3">
          <legend className="mb-1 text-sm font-medium">Type</legend>
          {[
            ["movie", "Movie", "Videos directly in the project"],
            ["anime", "Anime", "Seasons with episodes"],
          ].map(([value, label, hint], i) => (
            <label
              key={value}
              className="cursor-pointer rounded-md border border-line p-3 text-sm has-checked:border-accent"
            >
              <input
                type="radio"
                name="kind"
                value={value}
                defaultChecked={i === 0}
                className="mr-2 accent-accent"
              />
              <span className="font-medium">{label}</span>
              <span className="mt-1 block text-xs text-muted">{hint}</span>
            </label>
          ))}
        </fieldset>
        <Field label="Name">
          <input name="name" className="field" required maxLength={200} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Spoken language">
            <LanguageSelect name="source_language" optional />
          </Field>
          <Field label="Translate to">
            <LanguageSelect name="target_language" value="bn" />
          </Field>
        </div>
        <Field label="Notes (optional)">
          <textarea name="description" rows={2} className="field" maxLength={5000} />
        </Field>
        <ErrorNote error={create.error} />
        <div className="flex justify-end">
          <Button type="submit" kind="primary" disabled={create.isPending}>
            Create project
          </Button>
        </div>
      </form>
    </Modal>
  );
}
