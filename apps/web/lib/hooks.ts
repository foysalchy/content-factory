import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api } from "./api";
import type { Me } from "./types";

export const useMe = () =>
  useQuery({ queryKey: ["me"], queryFn: () => api<Me>("GET", "/auth/me"), staleTime: 60_000 });

export function useCan() {
  const role = useMe().data?.role;
  return { edit: role === "owner" || role === "editor", own: role === "owner" };
}

/** Send a change, then refresh everything on screen that may depend on it. */
export function useAction<T, R = void>(send: (input: T) => Promise<R>, onSuccess?: (r: R) => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: send,
    onSuccess: async (result) => {
      await client.invalidateQueries();
      onSuccess?.(result);
    },
  });
}

/** Refresh the affected data when a worker or another tab changes something. */
export function useLiveUpdates() {
  const client = useQueryClient();
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const changed = new Set<string>();
    const refresh = () => {
      timer = undefined;
      const all = changed.has("*");
      void client.invalidateQueries({
        predicate: ({ queryKey: [name, id] }) =>
          name !== "me" &&
          // Pages about one item only refresh when that item changed.
          (all || !["project", "source"].includes(String(name)) || changed.has(String(id))),
      });
      changed.clear();
    };
    const mark = (...ids: string[]) => {
      ids.forEach((id) => changed.add(id));
      // Events come in bursts, so gather them for a moment.
      timer ??= setTimeout(refresh, 400);
    };
    const events = new EventSource("/api/v1/events");
    // Something may have been missed while the stream was down.
    events.addEventListener("ready", () => mark("*"));
    events.onmessage = (event) => {
      const change = JSON.parse(event.data) as { project_id?: string; source_id?: string };
      mark(change.project_id ?? "", change.source_id ?? "", "");
    };
    return () => {
      events.close();
      clearTimeout(timer);
    };
  }, [client]);
}
