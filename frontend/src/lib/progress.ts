import type { Repo, RepoStatus } from "@/lib/api";

export type StageStatus = Exclude<RepoStatus, "queued" | "ready" | "failed">;

export const STAGES: { status: StageStatus; label: string }[] = [
  { status: "cloning", label: "Clone the repository" },
  { status: "scanning", label: "Find source files" },
  { status: "chunking", label: "Split code into searchable pieces" },
  { status: "embedding", label: "Build the search index" },
];

export type StepState = "done" | "active" | "pending" | "failed";

/**
 * State of one pipeline stage given the repo's status. For a failed job, `failedAt` is the
 * last stage seen running (if known): stages before it are done, it failed, the rest never ran.
 */
export function stepState(stage: StageStatus, status: RepoStatus, failedAt: StageStatus | null): StepState {
  const order = STAGES.map((s) => s.status);
  const i = order.indexOf(stage);
  if (status === "ready") return "done";
  if (status === "queued") return "pending";
  if (status === "failed") {
    if (failedAt === null) return "pending";
    const f = order.indexOf(failedAt);
    return i < f ? "done" : i === f ? "failed" : "pending";
  }
  const current = order.indexOf(status);
  return i < current ? "done" : i === current ? "active" : "pending";
}

export function isActive(status: RepoStatus): boolean {
  return status !== "ready" && status !== "failed";
}

/** Percent complete for stages that report counts, or null when there's nothing to measure. */
export function percent(repo: Pick<Repo, "processed" | "total">): number | null {
  if (repo.total <= 0) return null;
  return Math.min(100, Math.round((repo.processed / repo.total) * 100));
}

const SKIP_REASONS: Record<string, [singular: string, plural: string]> = {
  lockfile: ["lockfile", "lockfiles"],
  binary_or_generated: ["binary or generated file", "binary or generated files"],
  binary: ["binary file", "binary files"],
  minified: ["minified file", "minified files"],
  too_large: ["file over 500 KB", "files over 500 KB"],
  empty: ["empty file", "empty files"],
  unreadable: ["unreadable file", "unreadable files"],
  ignored_dir: ["file in a dependency or build folder", "files in dependency or build folders"],
  over_file_limit: ["file over the 2,000-file limit", "files over the 2,000-file limit"],
};

/** "Skipped 6 binary or generated files and 1 lockfile." or null when nothing was skipped. */
export function describeSkipped(skipped: Record<string, number>): string | null {
  const parts = Object.entries(skipped)
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1])
    .map(([reason, n]) => {
      const [one, many] = SKIP_REASONS[reason] ?? ["other file", "other files"];
      return `${n.toLocaleString()} ${n === 1 ? one : many}`;
    });
  if (parts.length === 0) return null;
  const list = parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
  return `Skipped ${list}.`;
}

export function statusLabel(repo: Pick<Repo, "status">): string {
  switch (repo.status) {
    case "ready":
      return "Ready";
    case "failed":
      return "Failed";
    case "queued":
      return "Waiting to start";
    default:
      return STAGES.find((s) => s.status === repo.status)?.label ?? "Indexing";
  }
}

const RTF = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

export function timeAgo(iso: string, now: number = Date.now()): string {
  const seconds = Math.round((new Date(iso).getTime() - now) / 1000);
  const abs = Math.abs(seconds);
  if (abs < 60) return RTF.format(seconds, "second");
  if (abs < 3600) return RTF.format(Math.round(seconds / 60), "minute");
  if (abs < 86400) return RTF.format(Math.round(seconds / 3600), "hour");
  return RTF.format(Math.round(seconds / 86400), "day");
}
