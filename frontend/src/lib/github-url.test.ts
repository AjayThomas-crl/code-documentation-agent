import { describe, expect, it } from "vitest";

import { parseRepoInput } from "./github-url";

describe("parseRepoInput", () => {
  it.each([
    ["pallets/itsdangerous", "pallets", "itsdangerous", null],
    ["https://github.com/pallets/itsdangerous", "pallets", "itsdangerous", null],
    ["github.com/pallets/itsdangerous.git", "pallets", "itsdangerous", null],
    ["  https://www.github.com/a-b/c.d_e/  ", "a-b", "c.d_e", null],
    ["o/r?tab=readme#top", "o", "r", null],
    ["o/r/tree/main", "o", "r", "main"],
    ["o/r/tree/feature/x-1", "o", "r", "feature/x-1"],
  ])("accepts %j", (input, owner, name, ref) => {
    const result = parseRepoInput(input);
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.repo).toEqual({ owner, name, ref });
    expect(result.url).toBe(`https://github.com/${owner}/${name}${ref ? `/tree/${ref}` : ""}`);
  });

  it.each([
    ["", "Enter a repository"],
    ["pallets", "Add the repository name"],
    ["https://gitlab.com/a/b", "Only repositories on github.com"],
    ["-bad/r", "valid GitHub owner"],
    ["o/..", "valid repository name"],
    ["o/r/blob/main/README.md", "repository root"],
    ["o/r/tree", "repository root"],
    ["o/r/tree/a..b", "branch or tag"],
  ])("rejects %j", (input, message) => {
    const result = parseRepoInput(input);
    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error).toContain(message);
  });
});
