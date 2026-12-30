import os
import stat
from dataclasses import dataclass
from enum import StrEnum

from branchkeeper.conf import inactive_reason, load_config
from branchkeeper.database.connections import resolve
from branchkeeper.exceptions import BranchKeeperError, NotAGitRepository
from branchkeeper.git.repository import MINIMUM_GIT_VERSION, GitRepository, git_version
from branchkeeper.services.registry import Registry, registry_path
from branchkeeper.services.status import CONFIGURE_CALL


class Outcome(StrEnum):
    OK = "ok"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True)
class Check:
    outcome: Outcome
    message: str
    hint: str | None = None


def ok(message):
    return Check(Outcome.OK, message)


def warn(message, hint=None):
    return Check(Outcome.WARN, message, hint)


def fail(message, hint=None):
    return Check(Outcome.FAIL, message, hint)


def run_checks(raw_config, *, debug, base_dir, process_resolution):
    """Check that BranchKeeper can work here. Reads only; changes nothing."""
    checks = []

    try:
        version = git_version()
    except BranchKeeperError as error:
        return [fail(error.message, error.hint)]
    version_text = ".".join(map(str, version))
    if version[:2] < MINIMUM_GIT_VERSION:
        minimum = ".".join(map(str, MINIMUM_GIT_VERSION))
        return [fail(f"Git {version_text} is older than {minimum}.", f"Install Git {minimum} or later.")]
    checks.append(ok(f"Git {version_text}"))

    repo = GitRepository(base_dir)
    try:
        root, common_dir = repo.locate()
    except NotAGitRepository as error:
        return [*checks, fail(error.message, error.hint)]
    checks.append(ok(f"Git repository at {root}"))
    checks.extend(_git_state_checks(repo))

    try:
        config = load_config(raw_config)
    except BranchKeeperError as error:
        return [*checks, fail(error.message, error.hint)]
    checks.append(ok("BRANCHKEEPER settings are valid"))
    checks.append(_activation_check(config, debug))
    checks.extend(_registry_checks(registry_path(common_dir)))
    checks.extend(_shared_branch_checks(repo, config))
    checks.extend(_settings_checks(raw_config, config, debug, base_dir, process_resolution))
    return checks


def _git_state_checks(repo):
    checks = []
    operation = repo.operation_in_progress()
    if operation is not None:
        checks.append(warn(f"A {operation} is in progress; sync will refuse until it is finished."))
    elif repo.has_unmerged_paths():
        checks.append(warn("There are unmerged paths; sync will refuse until they are resolved."))
    elif repo.current_branch() is None:
        checks.append(warn("HEAD is detached.", "Check out a branch with `git switch <branch>`."))
    else:
        checks.append(ok(f"On branch {repo.current_branch()}"))
    if repo.is_shallow():
        checks.append(
            warn(
                "This is a shallow clone.",
                "Run `git fetch --unshallow` if branch history is needed.",
            )
        )
    return checks


def _activation_check(config, debug):
    reason = inactive_reason(config, debug)
    if reason is not None:
        return warn(
            f"BranchKeeper is inactive: {reason}.",
            "Commands that change state will refuse to run.",
        )
    if not debug:
        return warn("BranchKeeper is active with DEBUG off because ALLOW_WITHOUT_DEBUG is True.")
    return ok("BranchKeeper is active (DEBUG is on)")


def _registry_checks(path):
    if not path.is_file():
        return [fail(f"No registry at {path}.", "Run `python manage.py branchkeeper init`.")]
    try:
        Registry.open(path, readonly=True).close()
    except BranchKeeperError as error:
        return [fail(error.message, error.hint)]
    checks = [ok(f"Registry at {path}")]
    if not (os.access(path, os.W_OK) and os.access(path.parent, os.W_OK)):
        checks.append(fail(f"The registry at {path} is not writable by this user."))
    exposed = [
        candidate
        for candidate in (path.parent, path)
        if stat.S_IMODE(candidate.stat().st_mode) & (stat.S_IRWXG | stat.S_IRWXO)
    ]
    if exposed:
        names = ", ".join(str(candidate) for candidate in exposed)
        checks.append(
            fail(
                f"Readable by other users: {names}.",
                f"Run `chmod 700 {path.parent}` and `chmod 600 {path}`.",
            )
        )
    else:
        checks.append(ok("Registry is accessible only by its owner"))
    return checks


def _shared_branch_checks(repo, config):
    local = set(repo.local_branches())
    shared = config.database.shared_branches
    missing = [branch for branch in shared if branch not in local]
    if not missing:
        return [ok(f"Shared branches exist: {', '.join(shared)}")]
    message = f"SHARED_BRANCHES not found as local branches: {', '.join(missing)}."
    hint = "Create them from the remote, for example `git branch develop origin/develop`."
    if len(missing) == len(shared):
        return [fail(message, hint)]
    return [warn(message, hint)]


def _settings_checks(raw_config, config, debug, base_dir, process_resolution):
    if inactive_reason(config, debug) is not None:
        return []
    try:
        current = resolve(raw_config, debug=debug, base_dir=base_dir)
    except BranchKeeperError as error:
        return [fail(f"No database can be resolved for this branch: {error.message}", error.hint)]
    if current is None:
        return []
    if process_resolution is None:
        return [
            fail(
                "settings.py does not call branchkeeper.configure_databases().",
                f"Add `{CONFIGURE_CALL}` after DEBUG and BRANCHKEEPER are defined.",
            )
        ]
    if process_resolution.database_name != current.database_name:
        return [
            warn(
                f"Settings resolved {process_resolution.database_name!r}, but the branch now "
                f"resolves to {current.database_name!r}."
            )
        ]
    return [ok(f"Settings use database {current.database_name!r}")]
