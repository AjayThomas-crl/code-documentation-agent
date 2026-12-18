"use client";

import { useState, useSyncExternalStore } from "react";

import { ChatPanel } from "@/components/chat-panel";
import { CodeViewer, type CodeTarget } from "@/components/code-viewer";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import type { Repo } from "@/lib/api";

const WIDE = "(min-width: 1024px)";

function useIsWide(): boolean {
  return useSyncExternalStore(
    (notify) => {
      const mq = window.matchMedia(WIDE);
      mq.addEventListener("change", notify);
      return () => mq.removeEventListener("change", notify);
    },
    () => window.matchMedia(WIDE).matches,
    () => true,
  );
}

/** Chat on the left; cited code beside it on wide screens, or in a sheet on narrow ones. */
export function RepoWorkspace({ repo }: { repo: Repo }) {
  const [target, setTarget] = useState<CodeTarget | null>(null);
  const wide = useIsWide();

  return (
    <div className={target && wide ? "grid grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] gap-8" : undefined}>
      <div className={target && wide ? "min-w-0" : "max-w-3xl"}>
        <ChatPanel repo={repo} active={target} onOpen={setTarget} />
      </div>

      {target && wide && (
        <div className="sticky top-6 h-[calc(100vh-3rem)] self-start">
          <CodeViewer repoId={repo.id} target={target} onClose={() => setTarget(null)} />
        </div>
      )}

      {!wide && (
        <Sheet open={target !== null} onOpenChange={(open) => !open && setTarget(null)}>
          <SheetContent side="bottom" className="gap-0 p-2 data-[side=bottom]:h-[85vh]" showCloseButton={false}>
            <SheetTitle className="sr-only">Cited code</SheetTitle>
            {target && <CodeViewer repoId={repo.id} target={target} onClose={() => setTarget(null)} />}
          </SheetContent>
        </Sheet>
      )}
    </div>
  );
}
