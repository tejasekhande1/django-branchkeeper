import os
import subprocess
from pathlib import Path

AUTHOR_NAME = "BranchKeeper Tests"
AUTHOR_EMAIL = "tests@branchkeeper.invalid"

# Ignore the developer's and the system's Git config, and any repository
# a calling Git hook may have exported.
HERMETIC_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": AUTHOR_NAME,
    "GIT_AUTHOR_EMAIL": AUTHOR_EMAIL,
    "GIT_COMMITTER_NAME": AUTHOR_NAME,
    "GIT_COMMITTER_EMAIL": AUTHOR_EMAIL,
}
UNSET_ENV = ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"]


def run(args, *, cwd, env=None):
    """Run a command and return its stdout, raising with stderr on failure."""
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(
            f"{' '.join(map(str, args))} exited with {result.returncode}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result.stdout


class GitRepo:
    def __init__(self, path):
        self.path = Path(path)

    @classmethod
    def init(cls, path):
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        run(["git", "init", "--quiet", "--initial-branch=main"], cwd=path)
        repo = cls(path)
        repo.git("config", "user.name", AUTHOR_NAME)
        repo.git("config", "user.email", AUTHOR_EMAIL)
        repo.git("commit", "--quiet", "--allow-empty", "-m", "initial commit")
        return repo

    def git(self, *args):
        return run(["git", *args], cwd=self.path).strip()

    def attempt(self, *args):
        """Run a git command expected to stop part-way, such as a conflicting merge."""
        return subprocess.run(["git", *args], cwd=self.path, capture_output=True, text=True)

    def current_branch(self):
        return self.git("branch", "--show-current")

    def commit_all(self, message):
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", message)
        return self.git("rev-parse", "HEAD")

    def commit_file(self, name, content, message):
        (self.path / name).write_text(content)
        return self.commit_all(message)

    def branch_exists(self, branch):
        result = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
            cwd=self.path,
            capture_output=True,
        )
        return result.returncode == 0

    def checkout(self, branch, *, create=False):
        if create:
            self.git("switch", "--quiet", "--create", branch)
        else:
            self.git("switch", "--quiet", branch)

    def add_worktree(self, path, branch):
        """Add a linked worktree at ``path`` on ``branch``, creating the branch if needed."""
        path = Path(path)
        if self.branch_exists(branch):
            self.git("worktree", "add", "--quiet", str(path), branch)
        else:
            self.git("worktree", "add", "--quiet", "-b", branch, str(path))
        return type(self)(path)
