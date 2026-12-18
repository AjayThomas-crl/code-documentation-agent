"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useMemo, useState } from "react";

import { Button } from "@/components/ui/button";
import { createRepo } from "@/lib/api";
import { parseRepoInput } from "@/lib/github-url";

const GITHUB_PREFIX = /^\s*(https?:\/\/)?(www\.)?github\.com\//i;

export function RepoUrlForm() {
  const router = useRouter();
  const [value, setValue] = useState("");
  const [touched, setTouched] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [serverError, setServerError] = useState<string | null>(null);
  const parsed = useMemo(() => parseRepoInput(value), [value]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!parsed.ok) return;
    setSubmitting(true);
    setServerError(null);
    try {
      const repo = await createRepo(parsed.url);
      router.push(`/repos/${repo.id}`);
    } catch (err) {
      setServerError(err instanceof Error ? err.message : "Couldn't start indexing.");
      setSubmitting(false);
    }
  }

  const invalid = touched && !parsed.ok;

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-3">
      <label htmlFor="repo" className="block text-sm font-medium">
        Public GitHub repository
      </label>
      <div className="flex h-14 items-stretch overflow-hidden rounded-xl border border-input bg-card text-base transition-shadow focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/25 sm:text-lg aria-invalid:border-destructive has-[input[aria-invalid=true]]:border-destructive">
        <span
          aria-hidden
          className="flex select-none items-center pl-4 font-mono text-muted-foreground"
        >
          github.com/
        </span>
        <input
          id="repo"
          name="repo"
          value={value}
          // Pasting a full URL drops the part already shown as the prefix.
          onChange={(e) => {
            setValue(e.target.value.replace(GITHUB_PREFIX, ""));
            setServerError(null);
          }}
          onBlur={() => value && setTouched(true)}
          placeholder="owner/repo"
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          aria-invalid={invalid}
          aria-describedby="repo-hint"
          className="min-w-0 flex-1 bg-transparent pr-4 font-mono outline-none placeholder:text-muted-foreground/60"
        />
      </div>

      <p id="repo-hint" aria-live="polite" className="min-h-6 text-sm">
        {parsed.ok ? (
          <span className="text-muted-foreground">
            Will index{" "}
            <span className="rounded bg-highlight px-1 py-0.5 font-mono text-highlight-foreground">
              {parsed.repo.owner}/{parsed.repo.name}
            </span>{" "}
            on {parsed.repo.ref ? <span className="font-mono">{parsed.repo.ref}</span> : "its default branch"}.
          </span>
        ) : invalid ? (
          <span className="text-destructive">{parsed.error}</span>
        ) : (
          <span className="text-muted-foreground">
            Paste a URL or type owner/repo. Add /tree/branch-name for a specific branch.
          </span>
        )}
      </p>

      {serverError && (
        <p role="alert" className="text-sm text-destructive">
          {serverError}
        </p>
      )}

      <Button type="submit" size="lg" disabled={submitting} className="h-11 px-5 text-base">
        {submitting ? "Starting…" : "Index repository"}
      </Button>
    </form>
  );
}
