import { useSyncExternalStore } from "react";
import { api, ApiError } from "./api";
import type { UploadState } from "./types";

export interface UploadTarget {
  projectId: string;
  title: string;
  seasonId?: string;
  episodeNo?: number;
}

export type UploadPhase = "waiting" | "sending" | "retrying" | "paused" | "done" | "failed";

export interface UploadItem {
  key: string;
  name: string;
  size: number;
  sent: number;
  phase: UploadPhase;
  error?: string;
  projectId: string;
  sourceId?: string;
}

interface Task {
  item: UploadItem;
  file: File;
  target: UploadTarget;
  uploadId?: string;
  abort?: AbortController;
}

const PARALLEL_PARTS = 3;
const ACTIVE: UploadPhase[] = ["waiting", "sending", "retrying"];

/** Sends files straight to storage in parts. Lives outside React, so changing page is safe. */
class UploadManager {
  private tasks: Task[] = [];
  private snapshot: UploadItem[] = [];
  private listeners = new Set<() => void>();
  private running = false;
  onDone: () => void = () => {};

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => void this.listeners.delete(listener);
  };
  getSnapshot = () => this.snapshot;

  get busy() {
    return this.tasks.some((t) => ACTIVE.includes(t.item.phase));
  }

  add(file: File, target: UploadTarget) {
    this.tasks.push({
      file,
      target,
      item: {
        key: crypto.randomUUID(),
        name: file.name,
        size: file.size,
        sent: 0,
        phase: "waiting",
        projectId: target.projectId,
      },
    });
    this.publish();
    void this.run();
  }

  pause(key: string) {
    const task = this.find(key);
    if (!task) return;
    this.update(task, { phase: "paused" });
    task.abort?.abort();
  }

  resume(key: string) {
    const task = this.find(key);
    if (!task) return;
    this.update(task, { phase: "waiting", error: undefined });
    void this.run();
  }

  async cancel(key: string) {
    const task = this.find(key);
    if (!task) return;
    this.tasks = this.tasks.filter((t) => t !== task);
    task.abort?.abort();
    this.publish();
    if (task.uploadId && task.item.phase !== "done") {
      await api("DELETE", `/uploads/${task.uploadId}`).catch(() => {});
      this.onDone();
    }
  }

  clearFinished() {
    this.tasks = this.tasks.filter((t) => t.item.phase !== "done");
    this.publish();
  }

  private find(key: string) {
    return this.tasks.find((t) => t.item.key === key);
  }

  private publish() {
    this.snapshot = this.tasks.map((t) => t.item);
    this.listeners.forEach((listener) => listener());
  }

  private update(task: Task, change: Partial<UploadItem>) {
    task.item = { ...task.item, ...change };
    this.publish();
  }

  private async run() {
    if (this.running) return;
    this.running = true;
    try {
      let task: Task | undefined;
      while ((task = this.tasks.find((t) => t.item.phase === "waiting"))) {
        await this.send(task);
      }
    } finally {
      this.running = false;
    }
  }

  private async send(task: Task) {
    const abort = (task.abort = new AbortController());
    const { signal } = abort;
    this.update(task, { phase: "sending" });
    try {
      const { file, target } = task;
      const upload = await this.retry(task, signal, () =>
        api<UploadState>(
          "POST",
          `/projects/${target.projectId}/uploads`,
          {
            filename: file.name,
            bytes: file.size,
            last_modified: file.lastModified,
            title: target.title,
            season_id: target.seasonId,
            episode_no: target.episodeNo,
          },
          signal,
        ),
      );
      task.uploadId = upload.id;
      await this.sendParts(task, upload, signal);
      const done = await this.retry(task, signal, () =>
        api<{ source_id: string }>("POST", `/uploads/${upload.id}/complete`, undefined, signal),
      );
      this.update(task, { phase: "done", sent: file.size, sourceId: done.source_id });
      this.onDone();
    } catch (error) {
      if (signal.aborted) return;
      abort.abort();
      const message =
        error instanceof ApiError
          ? error.message
          : "The file could not be read. It may have been moved or changed.";
      this.update(task, { phase: "failed", error: message });
    }
  }

  private async sendParts(task: Task, upload: UploadState, signal: AbortSignal) {
    const { file } = task;
    const stored = new Map(upload.parts.map((p) => [p.part_no, p.sha256]));
    const progress = new Map<number, number>();
    const report = (partNo: number, bytes: number) => {
      progress.set(partNo, bytes);
      if (signal.aborted) return;
      this.update(task, { sent: [...progress.values()].reduce((a, b) => a + b, 0) });
    };

    let next = 1;
    const worker = async () => {
      while (next <= upload.part_count) {
        signal.throwIfAborted();
        const partNo = next++;
        const start = (partNo - 1) * upload.part_bytes;
        const data = await file.slice(start, start + upload.part_bytes).arrayBuffer();
        const sha256 = await hash(data);
        // A stored part is kept only if it matches the file that was chosen now.
        if (stored.has(partNo) && stored.get(partNo) === sha256) {
          report(partNo, data.byteLength);
          continue;
        }
        await this.retry(task, signal, async () => {
          const { urls } = await api<{ urls: Record<number, string> }>(
            "POST",
            `/uploads/${upload.id}/sign`,
            { part_numbers: [partNo] },
            signal,
          );
          await put(urls[partNo], data, signal, (bytes) => report(partNo, bytes));
          await api("PUT", `/uploads/${upload.id}/parts/${partNo}`, { sha256 }, signal);
        });
        report(partNo, data.byteLength);
      }
    };
    await Promise.all(Array.from({ length: PARALLEL_PARTS }, worker));
  }

  /** Keep trying while the connection is down. Real refusals are reported at once. */
  private async retry<T>(task: Task, signal: AbortSignal, action: () => Promise<T>): Promise<T> {
    for (let attempt = 0; ; attempt++) {
      try {
        const result = await action();
        if (task.item.phase === "retrying") this.update(task, { phase: "sending" });
        return result;
      } catch (error) {
        if (signal.aborted || !(error instanceof ApiError) || !error.temporary) throw error;
        this.update(task, { phase: "retrying" });
        await wait(Math.min(30_000, 1000 * 2 ** attempt), signal);
      }
    }
  }
}

async function hash(data: ArrayBuffer): Promise<string | null> {
  // Browsers only offer hashing on localhost and HTTPS. The server still hashes the whole file.
  if (!crypto.subtle) return null;
  const digest = await crypto.subtle.digest("SHA-256", data);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

function put(
  url: string,
  data: ArrayBuffer,
  signal: AbortSignal,
  onProgress: (bytes: number) => void,
): Promise<void> {
  // fetch cannot report upload progress.
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const stop = () => xhr.abort();
    const fail = (status: number) =>
      reject(
        // A rejected signature has expired, and the next attempt gets a new one.
        new ApiError(status === 403 ? 503 : status, "storage_error", "Storage refused the file."),
      );
    xhr.open("PUT", url);
    xhr.upload.onprogress = (event) => onProgress(event.loaded);
    xhr.onload = () => (xhr.status < 300 ? resolve() : fail(xhr.status));
    xhr.onerror = () => fail(0);
    xhr.onabort = () => reject(new DOMException("Stopped", "AbortError"));
    xhr.onloadend = () => signal.removeEventListener("abort", stop);
    signal.addEventListener("abort", stop);
    xhr.send(data);
  });
}

function wait(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const finish = () => {
      clearTimeout(timer);
      window.removeEventListener("online", finish);
      signal.removeEventListener("abort", finish);
      if (signal.aborted) reject(signal.reason);
      else resolve();
    };
    const timer = setTimeout(finish, ms);
    window.addEventListener("online", finish);
    signal.addEventListener("abort", finish);
  });
}

export const uploads = new UploadManager();

const NONE: UploadItem[] = [];
export const useUploads = () =>
  useSyncExternalStore(uploads.subscribe, uploads.getSnapshot, () => NONE);
