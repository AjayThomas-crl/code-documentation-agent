"use client";

import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { getHealth, type HealthResponse } from "@/lib/api";

type State =
  | { kind: "loading" }
  | { kind: "ok"; health: HealthResponse }
  | { kind: "error"; message: string };

export function BackendStatus() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    getHealth(controller.signal)
      .then((health) => setState({ kind: "ok", health }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({ kind: "error", message: err instanceof Error ? err.message : "Unreachable" });
      });
    return () => controller.abort();
  }, []);

  if (state.kind === "loading") {
    return <Badge variant="outline">Checking backend…</Badge>;
  }
  if (state.kind === "error") {
    return <Badge variant="destructive">Backend unreachable: {state.message}</Badge>;
  }

  const { providers, version } = state.health;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Badge>Backend v{version}</Badge>
      <Badge variant={providers.deepseek ? "secondary" : "outline"}>
        DeepSeek {providers.deepseek ? "configured" : "no key"}
      </Badge>
      <Badge variant={providers.gemini ? "secondary" : "outline"}>
        Gemini {providers.gemini ? "configured" : "no key"}
      </Badge>
    </div>
  );
}
