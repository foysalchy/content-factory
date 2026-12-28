"use client";

import { useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { useAction } from "@/lib/hooks";
import type { Ownership, RightsState } from "@/lib/types";
import { Button, ErrorNote, Field, Modal, Tag } from "./ui";

const OWNERSHIP: Record<Ownership, string> = {
  owned: "I made it or own it",
  licensed: "I have a license",
  permission_granted: "The owner gave me permission",
  public_domain: "It is in the public domain",
};

export function RightsSummary({ state }: { state: RightsState }) {
  const { rights } = state;
  if (!rights) return <p className="text-sm text-muted">No permission details yet.</p>;
  return (
    <div className="space-y-3 text-sm">
      <div className="flex flex-wrap gap-2">
        <Tag tone={state.can_process ? "good" : "bad"}>
          {state.can_process ? "Upload allowed" : "Upload blocked"}
        </Tag>
        <Tag tone={state.can_publish ? "good" : "warn"}>
          {state.can_publish ? "Publishing allowed" : "Publishing not allowed"}
        </Tag>
        <Tag tone={rights.commercial_use ? "good" : "idle"}>
          {rights.commercial_use ? "Commercial use allowed" : "No commercial use"}
        </Tag>
      </div>
      {!state.can_process && <p className="text-bad">{state.problem}</p>}
      <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-[8rem_1fr]">
        <Row label="Ownership" value={OWNERSHIP[rights.ownership_status]} />
        <Row label="License" value={rights.license_type} />
        <Row label="Permission" value={rights.permission_details} />
        <Row label="Countries" value={rights.territories.join(", ") || "All"} />
        <Row label="Expires" value={rights.expires_at ? formatDate(rights.expires_at) : "Never"} />
        <Row label="Confirmed" value={formatDate(rights.confirmed_at)} />
      </dl>
      {rights.evidence_asset_id && <EvidenceLink id={rights.evidence_asset_id} />}
    </div>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  if (!value) return null;
  return (
    <>
      <dt className="text-muted">{label}</dt>
      <dd className="break-words whitespace-pre-wrap">{value}</dd>
    </>
  );
}

function EvidenceLink({ id }: { id: string }) {
  const [error, setError] = useState<unknown>();
  async function open() {
    // Opened first, because browsers block windows that open after a wait.
    const tab = window.open("about:blank");
    try {
      const { url } = await api<{ url: string }>("GET", `/assets/${id}/url`);
      if (tab) {
        tab.opener = null;
        tab.location.href = url;
      }
    } catch (e) {
      tab?.close();
      setError(e);
    }
  }
  return (
    <>
      <Button small onClick={() => void open()}>
        Open permission document
      </Button>
      <ErrorNote error={error} />
    </>
  );
}

export function RightsForm({
  path,
  title,
  state,
  onClose,
}: {
  /** For example /projects/123/rights */
  path: string;
  title: string;
  state: RightsState;
  onClose: () => void;
}) {
  const old = state.rights;
  const [ownership, setOwnership] = useState<Ownership>(old?.ownership_status ?? "owned");
  const needsDetails = ownership === "licensed" || ownership === "permission_granted";

  const save = useAction(async (form: FormData) => {
    const text = (name: string) => String(form.get(name) ?? "").trim();
    let evidence = old?.evidence_asset_id ?? null;
    const file = form.get("evidence");
    if (file instanceof File && file.size) {
      const body = new FormData();
      body.append("file", file);
      evidence = (await api<{ id: string }>("POST", "/evidence", body)).id;
    }
    const day = text("expires");
    await api("PUT", path, {
      ownership_status: ownership,
      license_type: text("license"),
      permission_details: text("details"),
      commercial_use: form.has("commercial"),
      publishing_allowed: form.has("publishing"),
      territories: text("territories")
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean),
      expires_at: day ? new Date(`${day}T23:59:59`).toISOString() : null,
      evidence_asset_id: evidence,
      confirmed: true,
    });
  }, onClose);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save.mutate(new FormData(event.currentTarget));
  }

  const oldDay = old?.expires_at ? new Date(old.expires_at) : null;
  return (
    <Modal title={title} onClose={onClose}>
      <form onSubmit={submit} className="space-y-4">
        <Field label="Why may you use this video?">
          <select
            className="field"
            value={ownership}
            onChange={(e) => setOwnership(e.target.value as Ownership)}
          >
            {Object.entries(OWNERSHIP).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="License type" hint="For example: Creative Commons BY, or a contract number.">
          <input name="license" className="field" defaultValue={old?.license_type} />
        </Field>
        <Field
          label={needsDetails ? "Permission details" : "Permission details (optional)"}
          hint="Who gave the permission, when, and what it covers."
        >
          <textarea
            name="details"
            rows={3}
            className="field"
            required={needsDetails}
            defaultValue={old?.permission_details}
          />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Permission ends on" hint="Leave empty if it does not end.">
            <input
              name="expires"
              type="date"
              className="field"
              defaultValue={oldDay ? oldDay.toLocaleDateString("en-CA") : ""}
            />
          </Field>
          <Field label="Allowed countries" hint="Separate with commas. Empty means all.">
            <input
              name="territories"
              className="field"
              defaultValue={old?.territories.join(", ")}
            />
          </Field>
        </div>
        <Field
          label="Permission document (optional)"
          hint={
            old?.evidence_asset_id
              ? "A document is saved. Choosing a new one replaces it."
              : "PDF or image, up to 20 MB."
          }
        >
          <input
            name="evidence"
            type="file"
            accept=".pdf,.png,.jpg,.jpeg,.webp"
            className="field"
          />
        </Field>
        <div className="space-y-2 text-sm">
          <Check name="publishing" checked={old?.publishing_allowed}>
            I may publish clips from this video
          </Check>
          <Check name="commercial" checked={old?.commercial_use}>
            I may earn money from it
          </Check>
          <Check name="confirmed" required>
            I confirm that these details are true
          </Check>
        </div>
        <ErrorNote error={save.error} />
        <div className="flex justify-end">
          <Button type="submit" kind="primary" disabled={save.isPending}>
            Save permission
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function Check({
  name,
  checked,
  required,
  children,
}: {
  name: string;
  checked?: boolean;
  required?: boolean;
  children: string;
}) {
  return (
    <label className="flex items-start gap-2">
      <input
        type="checkbox"
        name={name}
        defaultChecked={checked}
        required={required}
        className="mt-0.5 size-4 accent-accent"
      />
      {children}
    </label>
  );
}
