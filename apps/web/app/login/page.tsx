"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Button, ErrorNote, Field, Loaded } from "@/components/ui";
import { api } from "@/lib/api";

export default function LoginPage() {
  const setup = useQuery({
    queryKey: ["setup"],
    queryFn: () => api<{ registration_open: boolean }>("GET", "/auth/setup"),
  });
  return (
    <main className="grid min-h-dvh place-items-center p-5">
      <div className="w-full max-w-sm">
        <p className="mb-6 text-lg font-semibold text-accent">Content Factory</p>
        <Loaded query={setup}>{(data) => <AuthForm canRegister={data.registration_open} />}</Loaded>
      </div>
    </main>
  );
}

function AuthForm({ canRegister }: { canRegister: boolean }) {
  const [creating, setCreating] = useState(canRegister);
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const client = useQueryClient();
  const router = useRouter();

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError(undefined);
    try {
      await api("POST", creating ? "/auth/register" : "/auth/login", body);
      client.clear();
      router.replace("/");
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <h1 className="text-2xl font-semibold">{creating ? "Create your account" : "Sign in"}</h1>
      {creating && (
        <>
          <Field label="Your name">
            <input name="name" className="field" autoComplete="name" required maxLength={200} />
          </Field>
          <Field label="Studio or channel name">
            <input
              name="organization"
              className="field"
              autoComplete="organization"
              required
              maxLength={200}
            />
          </Field>
        </>
      )}
      <Field label="Email">
        <input name="email" type="email" className="field" autoComplete="email" required />
      </Field>
      <Field label="Password" hint={creating ? "At least 10 characters." : undefined}>
        <input
          name="password"
          type="password"
          className="field"
          autoComplete={creating ? "new-password" : "current-password"}
          minLength={creating ? 10 : undefined}
          required
        />
      </Field>
      <ErrorNote error={error} />
      <Button type="submit" kind="primary" className="w-full" disabled={busy}>
        {creating ? "Create account" : "Sign in"}
      </Button>
      {canRegister && (
        <Button kind="quiet" className="w-full" onClick={() => setCreating(!creating)}>
          {creating ? "I already have an account" : "Create an account"}
        </Button>
      )}
    </form>
  );
}
