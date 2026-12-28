"use client";

import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import {
  Button,
  Confirm,
  ErrorNote,
  Field,
  Loaded,
  Modal,
  PageHead,
  Panel,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useAction, useCan, useMe } from "@/lib/hooks";
import type { Member, Role } from "@/lib/types";

const ROLES: Record<Role, string> = {
  owner: "Owner: everything, including members and deleting videos",
  editor: "Editor: projects, uploads and jobs",
  reviewer: "Reviewer: view, and later approve clips",
  viewer: "Viewer: view only",
};

const submit =
  (send: (form: FormData) => void) =>
  (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    send(new FormData(event.currentTarget));
  };

export default function SettingsPage() {
  const me = useMe().data!;
  const can = useCan();
  const [passwordKey, setPasswordKey] = useState(0);
  const rename = useAction((form: FormData) =>
    api("PATCH", "/organization", { name: form.get("name") }),
  );
  const password = useAction(
    (form: FormData) =>
      api("POST", "/auth/password", {
        current_password: form.get("current"),
        new_password: form.get("new"),
      }),
    () => setPasswordKey((k) => k + 1),
  );
  return (
    <>
      <PageHead title="Settings" />
      <div className="space-y-6">
        {can.own && (
          <Panel title="Studio">
            <form
              className="flex max-w-lg items-end gap-2"
              onSubmit={submit((form) => rename.mutate(form))}
            >
              <div className="grow">
                <Field label="Name">
                  <input
                    name="name"
                    className="field"
                    required
                    maxLength={200}
                    defaultValue={me.organization}
                  />
                </Field>
              </div>
              <Button type="submit" disabled={rename.isPending}>
                Save
              </Button>
            </form>
            <ErrorNote error={rename.error} />
          </Panel>
        )}
        <Members />
        <Panel title="Your password">
          <form
            key={passwordKey}
            className="max-w-sm space-y-4"
            onSubmit={submit((form) => password.mutate(form))}
          >
            <Field label="Current password">
              <input
                name="current"
                type="password"
                autoComplete="current-password"
                required
                className="field"
              />
            </Field>
            <Field label="New password" hint="At least 10 characters.">
              <input
                name="new"
                type="password"
                autoComplete="new-password"
                minLength={10}
                required
                className="field"
              />
            </Field>
            <ErrorNote error={password.error} />
            {password.isSuccess && (
              <p role="status" className="text-sm text-good">
                Password changed. Other devices were signed out.
              </p>
            )}
            <Button type="submit" disabled={password.isPending}>
              Change password
            </Button>
          </form>
        </Panel>
      </div>
    </>
  );
}

function Members() {
  const me = useMe().data!;
  const can = useCan();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Member | null>(null);
  const members = useQuery({
    queryKey: ["members"],
    queryFn: () => api<Member[]>("GET", "/members"),
  });
  const change = useAction((m: { id: string; role: string }) =>
    api("PATCH", `/members/${m.id}`, { role: m.role }),
  );
  const remove = useAction(
    (id: string) => api("DELETE", `/members/${id}`),
    () => setRemoving(null),
  );
  return (
    <Panel
      title="Members"
      actions={
        can.own && (
          <Button small onClick={() => setAdding(true)}>
            Add member
          </Button>
        )
      }
    >
      <ErrorNote error={change.error} />
      <Loaded query={members}>
        {(items) => (
          <ul className="divide-y divide-line text-sm">
            {items.map((member) => (
              <li
                key={member.user_id}
                className="flex flex-wrap items-center justify-between gap-3 py-2.5"
              >
                <span className="min-w-0">
                  <span className="block font-medium">{member.name}</span>
                  <span className="block break-all text-muted">{member.email}</span>
                </span>
                {can.own && member.user_id !== me.user_id ? (
                  <span className="flex gap-2">
                    <select
                      aria-label={`Role of ${member.name}`}
                      className="field"
                      value={member.role}
                      disabled={change.isPending}
                      onChange={(e) => change.mutate({ id: member.user_id, role: e.target.value })}
                    >
                      {Object.keys(ROLES).map((role) => (
                        <option key={role} value={role}>
                          {role}
                        </option>
                      ))}
                    </select>
                    <Button kind="danger" onClick={() => setRemoving(member)}>
                      Remove
                    </Button>
                  </span>
                ) : (
                  <span className="text-muted capitalize">{member.role}</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </Loaded>
      {adding && <AddMember onClose={() => setAdding(false)} />}
      {removing && (
        <Confirm
          title="Remove member"
          action="Remove member"
          onClose={() => setRemoving(null)}
          onConfirm={() => remove.mutate(removing.user_id)}
          pending={remove.isPending}
          error={remove.error}
        >
          <p>
            {removing.name} will lose access and their account will be deleted. Projects and videos
            stay.
          </p>
        </Confirm>
      )}
    </Panel>
  );
}

function AddMember({ onClose }: { onClose: () => void }) {
  const add = useAction(
    (form: FormData) => api("POST", "/members", Object.fromEntries(form)),
    onClose,
  );
  return (
    <Modal title="Add member" onClose={onClose}>
      <form className="space-y-4" onSubmit={submit((form) => add.mutate(form))}>
        <Field label="Name">
          <input name="name" className="field" required maxLength={200} />
        </Field>
        <Field label="Email">
          <input name="email" type="email" className="field" required />
        </Field>
        <Field
          label="First password"
          hint="Give it to them yourself. They can change it in Settings."
        >
          <input name="password" className="field" minLength={10} required autoComplete="off" />
        </Field>
        <Field label="Role">
          <select name="role" className="field" defaultValue="editor">
            {Object.entries(ROLES).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </Field>
        <ErrorNote error={add.error} />
        <div className="flex justify-end">
          <Button type="submit" kind="primary" disabled={add.isPending}>
            Add member
          </Button>
        </div>
      </form>
    </Modal>
  );
}
