import hashlib
import os

from branchkeeper.exceptions import SYNC_COMMAND, DetachedHead, GitStateError
from branchkeeper.types import BranchIdentity

# How to finish or abandon each operation `operation_in_progress()` reports.
FINISH_COMMANDS = {
    "rebase": ("git rebase --continue", "git rebase --abort"),
    "am": ("git am --continue", "git am --abort"),
    "cherry-pick": ("git cherry-pick --continue", "git cherry-pick --abort"),
    "revert": ("git revert --continue", "git revert --abort"),
    "merge": ("git commit", "git merge --abort"),
    "bisect": ("git bisect reset", "git bisect reset"),
}


def worktree_key(path):
    """Stable key for a worktree: the same for every path that resolves to it."""
    real_path = os.path.realpath(path)
    return hashlib.sha256(real_path.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def detect(repo, config, repository_key):
    """Return the ``BranchIdentity`` of the worktree ``repo`` runs in.

    ``repository_key`` comes from the registry, where ``init`` stores it once,
    so it survives moving the clone.

    While a rebase is in progress HEAD is detached; the identity is then the
    branch being rebased. Callers that change state must still call
    ``require_clean_state``, which refuses during a rebase.
    """
    root = repo.repository_root()
    commit = repo.current_commit()
    branch = repo.current_branch() or repo.rebase_head_name()
    if branch is None:
        if not config.git.allow_detached_head:
            raise DetachedHead(f"HEAD is detached at {commit[:12]} in {root}.")
        branch = f"detached/{commit[:12]}"
    return BranchIdentity(
        repository_key=repository_key,
        worktree_key=worktree_key(root),
        worktree_path=root,
        branch_name=branch,
        commit=commit,
    )


def require_clean_state(repo, config):
    """Refuse to change state while Git is part-way through an operation."""
    operation = repo.operation_in_progress()
    if operation is not None:
        finish, abandon = FINISH_COMMANDS[operation]
        hint = f"Finish it with `{finish}`"
        if abandon != finish:
            hint += f" or abandon it with `{abandon}`"
        raise GitStateError(
            f"A {operation} is in progress in {repo.repository_root()}.",
            hint=f"{hint}, then run `{SYNC_COMMAND}`.",
        )
    if repo.has_unmerged_paths():
        raise GitStateError(
            f"There are unmerged paths in {repo.repository_root()}.",
            code="unmerged-paths",
            hint=f"Resolve the conflicts and `git add` the files, then run `{SYNC_COMMAND}`.",
        )
    if config.safety.require_clean_git_state and repo.has_uncommitted_changes():
        raise GitStateError(
            f"There are uncommitted changes in {repo.repository_root()}.",
            code="uncommitted-changes",
            hint=(
                "Commit or stash them, or set "
                "BRANCHKEEPER['SAFETY']['REQUIRE_CLEAN_GIT_STATE'] = False."
            ),
        )
