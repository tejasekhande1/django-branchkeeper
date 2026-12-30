import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from branchkeeper.exceptions import GitError, GitNotFound, NotAGitRepository

# Files and directories Git keeps in the (per-worktree) Git directory while
# an operation is in progress, in the order they are checked.
IN_PROGRESS_MARKERS = [
    ("rebase-merge", "rebase"),
    ("rebase-apply", "rebase"),  # also `git am`; told apart by rebase-apply/applying
    ("CHERRY_PICK_HEAD", "cherry-pick"),
    ("REVERT_HEAD", "revert"),
    ("MERGE_HEAD", "merge"),
    ("BISECT_LOG", "bisect"),
]

SCP_LIKE_URL = re.compile(r"^(?:[^@/]+@)?(?P<host>[^:/]+):(?P<path>.+)$")
GIT_VERSION = re.compile(r"git version (\d+)\.(\d+)(?:\.(\d+))?")
# --path-format=absolute arrived in Git 2.31.
MINIMUM_GIT_VERSION = (2, 31)


def git_version():
    """The installed Git version as a tuple, such as ``(2, 54, 0)``."""
    executable = shutil.which("git")
    if executable is None:
        raise GitNotFound("The git executable was not found on PATH.")
    output = subprocess.run(
        [executable, "--version"], capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"}
    ).stdout
    match = GIT_VERSION.search(output)
    if match is None:
        raise GitError(f"Could not read the Git version from {output.strip()!r}.")
    return tuple(int(part or 0) for part in match.groups())


class GitRepository:
    """Thin wrapper around the ``git`` executable, run from ``cwd``."""

    def __init__(self, cwd):
        self.cwd = Path(cwd)
        self._executable = None

    def _git(self):
        if self._executable is None:
            executable = shutil.which("git")
            if executable is None:
                raise GitNotFound("The git executable was not found on PATH.")
            self._executable = executable
        return self._executable

    def _run(self, *args, ok_codes=(0,)):
        """Run git and return ``(returncode, stdout)``; raise on any other exit code."""
        # LC_ALL=C keeps Git's messages in English so errors can be recognized.
        env = {**os.environ, "LC_ALL": "C"}
        try:
            result = subprocess.run(
                [self._git(), *args],
                cwd=self.cwd,
                env=env,
                capture_output=True,
                encoding="utf-8",
                errors="surrogateescape",
            )
        except FileNotFoundError:
            raise NotAGitRepository(f"{self.cwd} does not exist.") from None
        if result.returncode in ok_codes:
            return result.returncode, result.stdout.rstrip("\n")
        stderr = result.stderr.strip()
        if "not a git repository" in stderr:
            raise NotAGitRepository(f"{self.cwd} is not inside a Git repository.")
        raise GitError(f"`git {' '.join(args)}` failed in {self.cwd}: {stderr}")

    def _output(self, *args):
        return self._run(*args)[1]

    def repository_root(self):
        return Path(self._output("rev-parse", "--show-toplevel"))

    def locate(self):
        """``(repository_root, git_common_dir)`` from a single git call."""
        output = self._output(
            "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir"
        )
        root, common_dir = output.splitlines()
        return Path(root), Path(common_dir)

    def git_common_dir(self):
        """The Git directory shared by all worktrees of this clone, as an absolute path."""
        return Path(self._output("rev-parse", "--path-format=absolute", "--git-common-dir"))

    def git_path(self, *names):
        """Absolute paths of ``names`` inside this worktree's Git directory."""
        args = [arg for name in names for arg in ("--git-path", name)]
        output = self._output("rev-parse", "--path-format=absolute", *args)
        return [Path(line) for line in output.splitlines()]

    def current_branch(self):
        """The checked-out branch, or ``None`` on a detached HEAD."""
        return self._output("branch", "--show-current") or None

    def current_commit(self):
        """The commit SHA of HEAD, or ``None`` when the branch has no commits yet."""
        code, output = self._run("rev-parse", "--verify", "--quiet", "HEAD", ok_codes=(0, 1))
        return output if code == 0 else None

    def is_detached_head(self):
        code, _ = self._run("symbolic-ref", "--quiet", "HEAD", ok_codes=(0, 1))
        return code == 1

    def operation_in_progress(self):
        """``"rebase"``, ``"am"``, ``"cherry-pick"``, ``"revert"``, ``"merge"``, ``"bisect"`` or ``None``."""
        paths = self.git_path(*(marker for marker, _ in IN_PROGRESS_MARKERS))
        for path, (marker, operation) in zip(paths, IN_PROGRESS_MARKERS):
            if path.exists():
                if marker == "rebase-apply" and (path / "applying").exists():
                    return "am"
                return operation
        return None

    def is_merge_or_rebase_in_progress(self):
        return self.operation_in_progress() is not None

    def rebase_head_name(self):
        """The branch being rebased, read from the rebase state, or ``None``."""
        for path in self.git_path("rebase-merge/head-name", "rebase-apply/head-name"):
            if path.exists():
                ref = path.read_text().strip()
                if ref.startswith("refs/heads/"):
                    return ref.removeprefix("refs/heads/")
        return None

    def has_unmerged_paths(self):
        return bool(self._output("ls-files", "--unmerged"))

    def has_uncommitted_changes(self):
        """Staged, unstaged or untracked changes. Untracked files count: a new
        migration file changes the branch's migration set before it is committed."""
        return bool(self._output("status", "--porcelain", "--untracked-files=normal"))

    def is_shallow(self):
        return self._output("rev-parse", "--is-shallow-repository") == "true"

    def remote_identity(self):
        """The ``origin`` remote, normalized for display, or ``None`` without one."""
        code, url = self._run("remote", "get-url", "origin", ok_codes=(0, 2))
        return normalize_remote_url(url) if code == 0 else None

    def local_branches(self):
        # Full ref names: %(refname:short) turns into "heads/x" when a tag is also named x.
        output = self._output("for-each-ref", "--format=%(refname)", "refs/heads")
        return [ref.removeprefix("refs/heads/") for ref in output.splitlines()]

    def is_ignored(self, path):
        code, _ = self._run("check-ignore", "--quiet", "--", str(path), ok_codes=(0, 1))
        return code == 0


def normalize_remote_url(url):
    """Map the SSH, scp-like and HTTPS forms of one remote to ``host/path``.

    Credentials and ports are dropped. Local paths keep their path. The
    result is for display only and must never contain a secret.
    """
    url = url.strip()
    if "://" in url:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        path = parts.path
    elif match := SCP_LIKE_URL.match(url):
        host = match["host"].lower()
        path = match["path"]
    else:
        host, path = "", url
    path = path.rstrip("/").removesuffix(".git")
    if not host:
        return path
    return f"{host}/{path.lstrip('/')}"
