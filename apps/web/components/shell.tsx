"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { api, ApiError } from "@/lib/api";
import { useLiveUpdates, useMe } from "@/lib/hooks";
import { uploads } from "@/lib/uploads";
import { Button, ErrorNote } from "./ui";
import { UploadTray } from "./upload-tray";

const NAV = [
  ["/", "Dashboard"],
  ["/projects", "Projects"],
  ["/library", "Video library"],
  ["/jobs", "Jobs"],
  ["/workers", "Workers"],
  ["/settings", "Settings"],
];

export function Shell({ children }: { children: ReactNode }) {
  const me = useMe();
  const router = useRouter();
  const signedOut = me.error instanceof ApiError && me.error.status === 401;

  useEffect(() => {
    if (signedOut) router.replace("/login");
  }, [signedOut, router]);

  if (me.data) return <SignedIn>{children}</SignedIn>;
  return (
    <main className="grid min-h-dvh place-items-center p-6 text-sm text-muted">
      {me.error && !signedOut ? (
        <div className="space-y-3 text-center">
          <ErrorNote error={me.error} />
          <Button onClick={() => void me.refetch()}>Try again</Button>
        </div>
      ) : (
        "Loading…"
      )}
    </main>
  );
}

function SignedIn({ children }: { children: ReactNode }) {
  const me = useMe().data!;
  const path = usePathname();
  const client = useQueryClient();
  const router = useRouter();
  useLiveUpdates();

  useEffect(() => {
    uploads.onDone = () => void client.invalidateQueries();
    const warn = (event: BeforeUnloadEvent) => {
      if (uploads.busy) event.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [client]);

  async function signOut() {
    await api("POST", "/auth/logout").catch(() => {});
    client.clear();
    router.replace("/login");
  }

  return (
    <div className="lg:grid lg:min-h-dvh lg:grid-cols-[13rem_1fr]">
      <aside className="border-line bg-panel max-lg:border-b lg:border-r">
        <div className="flex flex-col gap-4 p-4 lg:sticky lg:top-0 lg:h-dvh">
          <div className="flex items-center justify-between">
            <Link href="/" className="font-semibold">
              Content Factory
            </Link>
            <Button kind="quiet" small className="lg:hidden" onClick={() => void signOut()}>
              Sign out
            </Button>
          </div>
          <nav aria-label="Main" className="flex gap-1 overflow-x-auto lg:flex-col">
            {NAV.filter(([href]) => href !== "/workers" || me.is_platform_admin).map(
              ([href, label]) => {
                const current =
                  href === "/"
                    ? path === "/"
                    : path.startsWith(href) || (href === "/library" && path.startsWith("/sources"));
                return (
                  <Link
                    key={href}
                    href={href}
                    aria-current={current ? "page" : undefined}
                    className={`rounded-md px-3 py-2 text-sm whitespace-nowrap ${
                      current ? "bg-raised font-medium" : "text-muted hover:text-text"
                    }`}
                  >
                    {label}
                  </Link>
                );
              },
            )}
          </nav>
          <div className="mt-auto text-sm max-lg:hidden">
            <p className="truncate">{me.name}</p>
            <p className="truncate text-xs text-muted">{me.organization}</p>
            <Button kind="quiet" small className="mt-2 -ml-2.5" onClick={() => void signOut()}>
              Sign out
            </Button>
          </div>
        </div>
      </aside>
      <main className="min-w-0 p-5 pb-40 lg:p-8 lg:pb-40">
        <div className="mx-auto max-w-6xl">{children}</div>
      </main>
      <UploadTray />
    </div>
  );
}
