"use client";

import Link from "next/link";
import {
  useEffect,
  useRef,
  type ButtonHTMLAttributes,
  type ComponentProps,
  type ReactNode,
} from "react";
import type { JobStatus } from "@/lib/types";

const BUTTONS = {
  primary: "bg-accent text-ink hover:bg-accent/85 font-semibold",
  plain: "border border-line bg-raised hover:border-muted",
  danger: "border border-bad/60 text-bad hover:bg-bad/10",
  quiet: "text-muted hover:text-text",
};
const buttonClass = (kind: keyof typeof BUTTONS, small?: boolean) =>
  `inline-flex items-center justify-center gap-2 rounded-md whitespace-nowrap disabled:cursor-not-allowed disabled:opacity-50 ${
    small ? "px-2.5 py-1 text-xs" : "px-3.5 py-2 text-sm"
  } ${BUTTONS[kind]}`;

export function Button({
  kind = "plain",
  small,
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: keyof typeof BUTTONS; small?: boolean }) {
  return <button type="button" {...props} className={`${buttonClass(kind, small)} ${className}`} />;
}

export function LinkButton({
  kind = "plain",
  ...props
}: ComponentProps<typeof Link> & { kind?: keyof typeof BUTTONS }) {
  return <Link {...props} className={buttonClass(kind)} />;
}

export function PageHead({
  title,
  above,
  children,
}: {
  title: string;
  above?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {above && <div className="mb-1 text-sm text-muted">{above}</div>}
        <h1 className="text-2xl font-semibold break-words">{title}</h1>
      </div>
      <div className="flex flex-wrap gap-2">{children}</div>
    </header>
  );
}

export function Panel({
  title,
  actions,
  children,
}: {
  title?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="rounded-lg border border-line bg-panel">
      {title && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3">
          <h2 className="font-medium">{title}</h2>
          <div className="flex gap-2">{actions}</div>
        </div>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

const TONES = {
  good: "bg-good/15 text-good",
  bad: "bg-bad/15 text-bad",
  info: "bg-info/15 text-info",
  warn: "bg-accent/15 text-accent",
  idle: "bg-raised text-muted",
};

export function Tag({ tone, children }: { tone: keyof typeof TONES; children: ReactNode }) {
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-medium whitespace-nowrap ${TONES[tone]}`}>
      {children}
    </span>
  );
}

const STATUS: Record<JobStatus | "ready", [keyof typeof TONES, string]> = {
  pending: ["idle", "Waiting"],
  processing: ["info", "Working"],
  completed: ["good", "Completed"],
  ready: ["good", "Ready"],
  failed: ["bad", "Failed"],
  cancelled: ["idle", "Cancelled"],
  needs_review: ["warn", "Needs review"],
};

export function Status({ value }: { value: JobStatus | "ready" }) {
  const [tone, label] = STATUS[value];
  return <Tag tone={tone}>{label}</Tag>;
}

export function Progress({ value, label }: { value: number; label: string }) {
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuenow={Math.round(value)}
      aria-valuemin={0}
      aria-valuemax={100}
      className="h-1.5 overflow-hidden rounded-full bg-raised"
    >
      <div className="h-full rounded-full bg-accent" style={{ width: `${value}%` }} />
    </div>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p role="alert" className="rounded-md border border-bad/40 bg-bad/10 px-3 py-2 text-sm text-bad">
      {error instanceof Error ? error.message : String(error)}
    </p>
  );
}

/** Loading, error and empty states for a query, so no page shows a blank space. */
export function Loaded<T>({
  query,
  children,
}: {
  query: { data: T | undefined; error: unknown; refetch: () => unknown };
  children: (data: T) => ReactNode;
}) {
  if (query.data !== undefined) return children(query.data);
  if (query.error)
    return (
      <div className="space-y-3">
        <ErrorNote error={query.error} />
        <Button onClick={() => void query.refetch()}>Try again</Button>
      </div>
    );
  return <p className="text-sm text-muted">Loading…</p>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-lg border border-dashed border-line px-6 py-10 text-center">
      <p className="font-medium">{title}</p>
      <div className="mt-2 text-sm text-muted">{children}</div>
    </div>
  );
}

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="block">
      <span className="mb-1 block text-sm font-medium">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-muted">{hint}</span>}
    </label>
  );
}

export function Modal({
  title,
  onClose,
  wide,
  children,
}: {
  title: string;
  onClose: () => void;
  wide?: boolean;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(event) => {
        // Closing a file picker also sends this event, from the input inside the dialog.
        if (event.target !== ref.current) return;
        event.preventDefault();
        onClose();
      }}
      className={`m-auto w-[calc(100%-2rem)] rounded-lg border border-line bg-panel text-text ${
        wide ? "max-w-4xl" : "max-w-lg"
      }`}
    >
      <div className="flex items-center justify-between border-b border-line px-5 py-3">
        <h2 className="font-semibold">{title}</h2>
        <Button kind="quiet" small onClick={onClose}>
          Close
        </Button>
      </div>
      <div className="p-5">{children}</div>
    </dialog>
  );
}

export function Confirm({
  title,
  children,
  action,
  onConfirm,
  onClose,
  pending,
  error,
}: {
  title: string;
  children: ReactNode;
  action: string;
  onConfirm: () => void;
  onClose: () => void;
  pending: boolean;
  error: unknown;
}) {
  return (
    <Modal title={title} onClose={onClose}>
      <div className="space-y-4 text-sm">
        {children}
        <ErrorNote error={error} />
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Keep it</Button>
          <Button kind="danger" onClick={onConfirm} disabled={pending}>
            {action}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
