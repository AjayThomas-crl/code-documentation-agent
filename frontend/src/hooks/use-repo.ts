"use client";

import { useEffect, useRef, useState } from "react";

import { ApiError, getRepo, type Repo, repoEventsUrl } from "@/lib/api";
import { isActive, type StageStatus, STAGES } from "@/lib/progress";

export type RepoState =
  | { kind: "loading" }
  | { kind: "not-found" }
  | { kind: "error"; message: string }
  | { kind: "loaded"; repo: Repo; lastStage: StageStatus | null };

const STAGE_SET = new Set<string>(STAGES.map((s) => s.status));

/**
 * Loads a repo and, while it's being indexed, follows its server-sent progress events.
 * `lastStage` remembers the last pipeline stage seen, so a failure can be shown at the step
 * where it happened.
 */
export function useRepo(id: string): [RepoState, () => void] {
  const [state, setState] = useState<RepoState>({ kind: "loading" });
  const [reload, setReload] = useState(0);
  const lastStage = useRef<StageStatus | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let source: EventSource | null = null;

    const apply = (repo: Repo) => {
      if (STAGE_SET.has(repo.status)) lastStage.current = repo.status as StageStatus;
      setState({ kind: "loaded", repo, lastStage: lastStage.current });
      if (!isActive(repo.status)) source?.close();
    };

    getRepo(id, controller.signal)
      .then((repo) => {
        apply(repo);
        if (!isActive(repo.status)) return;
        source = new EventSource(repoEventsUrl(id));
        source.addEventListener("progress", (e) => apply(JSON.parse((e as MessageEvent).data)));
        source.onerror = () => {
          // The browser retries on its own; if the stream is closed for good (e.g. the repo
          // was deleted), check where things stand once.
          if (source?.readyState === EventSource.CLOSED) {
            getRepo(id, controller.signal).then(apply, () => setState({ kind: "not-found" }));
          }
        };
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 404) setState({ kind: "not-found" });
        else setState({ kind: "error", message: err instanceof Error ? err.message : "Something went wrong." });
      });

    return () => {
      controller.abort();
      source?.close();
    };
  }, [id, reload]);

  return [state, () => setReload((n) => n + 1)];
}
