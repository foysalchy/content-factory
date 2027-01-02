import { useInfiniteQuery } from "@tanstack/react-query";
import { api, query } from "./api";
import type { Page } from "./types";

/** A cursor-paged list. `data` holds the rows loaded so far. */
export function usePages<T>(
  name: string,
  path: string,
  filters: Record<string, string | undefined> = {},
) {
  const result = useInfiniteQuery({
    queryKey: [name, "list", filters],
    queryFn: ({ pageParam }) =>
      api<Page<T>>("GET", path + query({ ...filters, cursor: pageParam })),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  return {
    data: result.data?.pages.flatMap((page) => page.items),
    error: result.error,
    refetch: result.refetch,
    more: result.hasNextPage ? () => void result.fetchNextPage() : undefined,
    loadingMore: result.isFetchingNextPage,
  };
}
