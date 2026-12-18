import { describe, expect, it } from "vitest";

import { describeSkipped, percent, statusLabel, stepState, timeAgo } from "./progress";

describe("stepState", () => {
  it("marks earlier stages done, the current one active and later ones pending", () => {
    expect(stepState("cloning", "chunking", null)).toBe("done");
    expect(stepState("scanning", "chunking", null)).toBe("done");
    expect(stepState("chunking", "chunking", null)).toBe("active");
    expect(stepState("embedding", "chunking", null)).toBe("pending");
  });

  it("treats queued as nothing started and ready as everything done", () => {
    expect(stepState("cloning", "queued", null)).toBe("pending");
    expect(stepState("embedding", "ready", null)).toBe("done");
  });

  it("shows a failure at the last stage seen running", () => {
    expect(stepState("cloning", "failed", "scanning")).toBe("done");
    expect(stepState("scanning", "failed", "scanning")).toBe("failed");
    expect(stepState("chunking", "failed", "scanning")).toBe("pending");
    // Opened after it failed: we don't know where, so no step is marked.
    expect(stepState("cloning", "failed", null)).toBe("pending");
  });
});

describe("percent", () => {
  it("rounds and caps at 100", () => {
    expect(percent({ processed: 1, total: 3 })).toBe(33);
    expect(percent({ processed: 5, total: 4 })).toBe(100);
    expect(percent({ processed: 0, total: 0 })).toBeNull();
  });
});

describe("describeSkipped", () => {
  it("writes a plain sentence, largest group first", () => {
    expect(describeSkipped({ lockfile: 1, binary_or_generated: 6 })).toBe(
      "Skipped 6 binary or generated files and 1 lockfile.",
    );
    expect(describeSkipped({ empty: 2, minified: 1, too_large: 1 })).toBe(
      "Skipped 2 empty files, 1 minified file and 1 file over 500 KB.",
    );
    expect(describeSkipped({ something_new: 3 })).toBe("Skipped 3 other files.");
  });

  it("returns null when nothing was skipped", () => {
    expect(describeSkipped({})).toBeNull();
    expect(describeSkipped({ lockfile: 0 })).toBeNull();
  });
});

describe("labels", () => {
  it("names statuses in user terms", () => {
    expect(statusLabel({ status: "embedding" })).toBe("Build the search index");
    expect(statusLabel({ status: "queued" })).toBe("Waiting to start");
    expect(statusLabel({ status: "ready" })).toBe("Ready");
  });

  it("formats relative times", () => {
    const now = Date.parse("2026-12-18T12:00:00Z");
    expect(timeAgo("2026-12-18T11:59:30Z", now)).toBe("30 seconds ago");
    expect(timeAgo("2026-12-18T11:00:00Z", now)).toBe("1 hour ago");
    expect(timeAgo("2026-12-16T12:00:00Z", now)).toBe("2 days ago");
  });
});
