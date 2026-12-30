SYNC_COMMAND = "python manage.py branchkeeper sync"


class BranchKeeperError(Exception):
    """Base for every error BranchKeeper reports to a user.

    Each subclass sets a stable ``code`` and a default ``hint`` that says what
    to do next. Callers can override either when they know more.
    """

    code = "branchkeeper-error"
    hint = None

    def __init__(self, message, *, code=None, hint=None):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if hint is not None:
            self.hint = hint

    def __str__(self):
        text = f"[{self.code}] {self.message}"
        if self.hint:
            text += f"\nHint: {self.hint}"
        return text


class ConfigurationError(BranchKeeperError):
    code = "invalid-configuration"
    hint = "Fix the BRANCHKEEPER setting in your settings module."


class BranchKeeperInactive(BranchKeeperError):
    code = "inactive"
    hint = (
        "BranchKeeper only changes state when DEBUG is True. To run it with "
        "DEBUG off, for example in CI, set BRANCHKEEPER['ALLOW_WITHOUT_DEBUG'] = True."
    )


class RegistryError(BranchKeeperError):
    code = "registry-error"
    hint = "Run `python manage.py branchkeeper doctor` to check the local registry."


class RegistryNotInitialized(RegistryError):
    code = "registry-not-initialized"
    hint = "Run `python manage.py branchkeeper init` in this repository."


class RegistryConflict(RegistryError):
    code = "registry-conflict"
    hint = "Run `python manage.py branchkeeper status` to see the existing records."


class InvalidDatabaseName(BranchKeeperError):
    code = "invalid-database-name"
    hint = (
        "BranchKeeper only manages databases it named itself; "
        "run `python manage.py branchkeeper status` to see them."
    )


class GitError(BranchKeeperError):
    code = "git-error"
    hint = "Check that `git status` works in this directory."


class GitNotFound(GitError):
    code = "git-not-found"
    hint = "Install Git and make sure `git` is on PATH."


class NotAGitRepository(GitError):
    code = "not-a-git-repository"
    hint = "Run the command from inside the project's Git repository."


class NoCommits(GitError):
    code = "no-commits"
    hint = "Make a first commit, then run the command again."


class DetachedHead(GitError):
    code = "detached-head"
    hint = (
        "Check out a branch with `git switch <branch>`, or set "
        "BRANCHKEEPER['GIT']['ALLOW_DETACHED_HEAD'] = True."
    )


class GitStateError(GitError):
    """A merge, rebase, cherry-pick or bisect is in progress, or paths are unmerged."""

    code = "git-operation-in-progress"
    hint = f"Finish or abort the Git operation in progress, then run `{SYNC_COMMAND}`."
