/**
 * Parses what a user types into the repository field. Mirrors the backend's rules
 * (backend/app/ingestion/github.py) so mistakes show up before anything is submitted.
 * The backend validates again; this is only for fast feedback.
 */

export type RepoInput = { owner: string; name: string; ref: string | null };

export type ParseResult = { ok: true; repo: RepoInput; url: string } | { ok: false; error: string };

const OWNER_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$/;
const REPO_RE = /^[A-Za-z0-9._-]{1,100}$/;
const REF_RE = /^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,200}$/;

export function parseRepoInput(raw: string): ParseResult {
  let text = raw.trim();
  if (!text) return { ok: false, error: "Enter a repository, like owner/repo." };

  // Accept a full URL, "github.com/owner/repo", or just "owner/repo".
  text = text.replace(/^https?:\/\//i, "").replace(/^(www\.)?github\.com\//i, "");
  if (/^[a-z0-9.-]+\.[a-z]{2,}\//i.test(text) && !text.includes("github.com")) {
    return { ok: false, error: "Only repositories on github.com are supported." };
  }
  text = text.split(/[?#]/)[0];

  const segments = text.split("/").filter(Boolean);
  if (segments.length < 2) return { ok: false, error: "Add the repository name: owner/repo." };

  const owner = segments[0];
  const name = segments[1].replace(/\.git$/, "");
  if (!OWNER_RE.test(owner)) return { ok: false, error: `"${owner}" isn't a valid GitHub owner name.` };
  if (!REPO_RE.test(name) || name === "." || name === "..") {
    return { ok: false, error: `"${name}" isn't a valid repository name.` };
  }

  let ref: string | null = null;
  const rest = segments.slice(2);
  if (rest.length > 0) {
    if (rest[0] !== "tree" || rest.length < 2) {
      return { ok: false, error: "Use the repository root, optionally with /tree/<branch>." };
    }
    ref = rest.slice(1).join("/");
    if (!REF_RE.test(ref)) return { ok: false, error: "That branch or tag name isn't supported." };
  }

  const url = `https://github.com/${owner}/${name}${ref ? `/tree/${ref}` : ""}`;
  return { ok: true, repo: { owner, name, ref }, url };
}
