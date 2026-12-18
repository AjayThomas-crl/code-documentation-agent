"""GitHub URL parsing and shallow cloning.

Only public repositories on github.com are accepted. Cloning never prompts for credentials and
checks out symlinks as plain files, so nothing in a clone can point outside its directory.
"""

import asyncio
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

# GitHub usernames: alphanumerics and single hyphens, max 39 chars, no leading hyphen.
_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
# Conservative branch/tag pattern: no spaces, no "..", no leading "-", no control chars.
_REF_RE = re.compile(r"^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,200}$")


class InvalidRepoUrlError(ValueError):
    """The URL is not a public github.com repository URL we accept."""


class CloneError(RuntimeError):
    """git clone failed; the message is safe to show to users."""


@dataclass(frozen=True)
class RepoRef:
    owner: str
    name: str
    ref: str | None = None

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def clone_url(self) -> str:
        return f"https://github.com/{self.owner}/{self.name}.git"

    @property
    def html_url(self) -> str:
        base = f"https://github.com/{self.owner}/{self.name}"
        return f"{base}/tree/{self.ref}" if self.ref else base

    def blob_url(
        self, commit: str, path: str, start: int | None = None, end: int | None = None
    ) -> str:
        url = f"https://github.com/{self.owner}/{self.name}/blob/{commit}/{path}"
        if start is not None:
            url += f"#L{start}" + (f"-L{end}" if end is not None and end != start else "")
        return url


def parse_github_url(raw: str) -> RepoRef:
    """Parse `https://github.com/<owner>/<repo>[.git][/tree/<ref>]` into a RepoRef.

    A missing scheme is allowed (`github.com/owner/repo`). Query strings and fragments are ignored.
    """
    text = raw.strip()
    if not text:
        raise InvalidRepoUrlError("Enter a GitHub repository URL.")
    if "://" not in text:
        text = "https://" + text

    parts = urlsplit(text)
    if parts.scheme not in ("https", "http"):
        raise InvalidRepoUrlError("Only https:// GitHub URLs are supported.")
    host = (parts.hostname or "").lower()
    if host not in ("github.com", "www.github.com"):
        raise InvalidRepoUrlError("Only repositories on github.com are supported.")
    if parts.username or parts.password or parts.port:
        raise InvalidRepoUrlError("The URL must not contain credentials or a port.")

    segments = [s for s in parts.path.split("/") if s]
    if len(segments) < 2:
        raise InvalidRepoUrlError("Use a repository URL like https://github.com/owner/repo.")

    owner, name = segments[0], segments[1]
    if name.endswith(".git"):
        name = name[: -len(".git")]
    if not _OWNER_RE.match(owner) or not _REPO_RE.match(name) or name in {".", ".."}:
        raise InvalidRepoUrlError("That doesn't look like a valid owner/repository name.")

    ref: str | None = None
    rest = segments[2:]
    if rest:
        if rest[0] != "tree" or len(rest) < 2:
            raise InvalidRepoUrlError(
                "Use the repository root URL, optionally with /tree/<branch>."
            )
        ref = "/".join(rest[1:])
        if not _REF_RE.match(ref):
            raise InvalidRepoUrlError("That branch or tag name isn't supported.")

    return RepoRef(owner=owner, name=name, ref=ref)


async def _run_git(*args: str, cwd: Path | None = None, timeout_s: float) -> str:
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",  # never ask for credentials (private repos fail fast)
        "GIT_LFS_SKIP_SMUDGE": "1",  # don't download LFS blobs
        "GIT_ASKPASS": "true",
    }
    proc = await asyncio.create_subprocess_exec(
        "git",
        *args,
        cwd=cwd,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise CloneError(
            f"Cloning took longer than {int(timeout_s)}s; the repository may be too large."
        ) from exc
    if proc.returncode != 0:
        raise CloneError(_explain_git_error(stderr.decode(errors="replace")))
    return stdout.decode().strip()


def _explain_git_error(stderr: str) -> str:
    low = stderr.lower()
    if "remote branch" in low and "not found" in low:
        return "That branch or tag doesn't exist in the repository."
    if "not found" in low or "could not read username" in low or "authentication" in low:
        return "Repository not found. Check the URL and make sure the repository is public."
    if "could not resolve host" in low or "unable to access" in low:
        return "Couldn't reach GitHub. Check the server's network connection."
    last = stderr.strip().splitlines()[-1:] or ["unknown error"]
    return f"git clone failed: {last[0][:200]}"


def _prepare_dest(dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)


async def shallow_clone(repo: RepoRef, dest: Path, timeout_s: float) -> str:
    """Shallow-clone `repo` into `dest` (replacing it) and return the checked-out commit SHA."""
    await asyncio.to_thread(_prepare_dest, dest)

    args = ["clone", "--depth", "1", "--single-branch", "--no-tags", "-c", "core.symlinks=false"]
    if repo.ref:
        args += ["--branch", repo.ref]
    args += ["--", repo.clone_url, str(dest)]
    await _run_git(*args, timeout_s=timeout_s)
    return await _run_git("rev-parse", "HEAD", cwd=dest, timeout_s=30)
