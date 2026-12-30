import copy
import logging
from dataclasses import dataclass

from django.core.exceptions import ImproperlyConfigured

from branchkeeper.conf import is_active, load_config
from branchkeeper.database.naming import shared_database_name
from branchkeeper.exceptions import (
    BranchKeeperError,
    DetachedHead,
    NotAGitRepository,
    RegistryError,
    RegistryNotInitialized,
)
from branchkeeper.git.detector import worktree_key
from branchkeeper.git.repository import GitRepository
from branchkeeper.services.registry import Registry, registry_path

logger = logging.getLogger("branchkeeper")


@dataclass(frozen=True, slots=True)
class Resolution:
    """What ``configure_databases()`` decided in this process."""

    branch_name: str
    worktree_key: str
    alias: str
    database_name: str
    from_branch_record: bool  # False: no record, fell back to a shared database


_resolution = None


def get_resolution():
    """The last ``Resolution`` in this process, or ``None`` if nothing was changed."""
    return _resolution


def configure_databases(databases, *, config, debug, base_dir):
    """Return ``databases`` with the alias pointed at the current branch's database.

    Called from ``settings.py`` on every settings import, so it only reads:
    two git calls and one read-only registry lookup. It never connects to a
    database, creates anything or takes the operation lock.

    Returns ``databases`` unchanged when BranchKeeper is disabled, DEBUG is
    off without the override, ``base_dir`` is not in a Git repository, or
    ``branchkeeper init`` has not run. Any other problem raises
    ``ImproperlyConfigured``: silently using the fallback database would
    point the developer at data they did not expect.
    """
    global _resolution
    _resolution = None
    try:
        resolution = resolve(config, debug=debug, base_dir=base_dir)
    except BranchKeeperError as error:
        raise ImproperlyConfigured(f"BranchKeeper could not choose a database.\n{error}") from error
    if resolution is None:
        return databases
    if resolution.alias not in databases:
        raise ImproperlyConfigured(
            f"BRANCHKEEPER['DATABASE']['ALIAS'] is {resolution.alias!r}, which is not in DATABASES."
        )
    _resolution = resolution
    configured = dict(databases)
    configured[resolution.alias] = copy.deepcopy(databases[resolution.alias])
    configured[resolution.alias]["NAME"] = resolution.database_name
    return configured


def resolve(raw_config, *, debug, base_dir):
    """The database the current branch of ``base_dir`` uses, as a ``Resolution``.

    ``None`` when BranchKeeper is inactive, outside a Git repository or not
    initialized. Raises ``BranchKeeperError`` for anything else.
    """
    config = load_config(raw_config)
    if not is_active(config, debug):
        logger.debug("BranchKeeper is inactive; DATABASES left unchanged.")
        return None
    alias = config.database.alias

    repo = GitRepository(base_dir)
    try:
        root, common_dir = repo.locate()
    except NotAGitRepository:
        logger.debug("%s is not in a Git repository; DATABASES left unchanged.", base_dir)
        return None
    branch = _branch_name(repo, config, root)

    try:
        registry = Registry.open(registry_path(common_dir), readonly=True)
    except RegistryNotInitialized:
        logger.debug("BranchKeeper is not initialized; DATABASES left unchanged.")
        return None
    with registry:
        key = worktree_key(root)
        record = registry.get_branch(key, branch)
        if record is not None:
            database = registry.get_database(record.database_id)
            if database is None:
                raise RegistryError(
                    f"Branch {branch!r} points at database record {record.database_id}, "
                    "which does not exist."
                )
            name = database.database_name
        else:
            name = _shared_name(registry, config, branch)
    return Resolution(
        branch_name=branch,
        worktree_key=key,
        alias=alias,
        database_name=name,
        from_branch_record=record is not None,
    )


def _branch_name(repo, config, root):
    branch = repo.current_branch()
    if branch is not None:
        return branch
    # HEAD is detached during a rebase; keep the database of the branch being rebased.
    branch = repo.rebase_head_name()
    if branch is not None:
        return branch
    commit = repo.current_commit()
    if not config.git.allow_detached_head:
        raise DetachedHead(f"HEAD is detached at {commit[:12]} in {root}.")
    return f"detached/{commit[:12]}"


def _shared_name(registry, config, branch):
    """The shared database a branch without a record uses.

    A base branch uses its own; any other branch the first base branch's.
    The name is computed when the shared database has no record yet.
    """
    shared_branches = config.database.shared_branches
    base_branch = branch if branch in shared_branches else shared_branches[0]
    shared = registry.get_shared_database(base_branch)
    if shared is not None:
        return shared.database_name
    return shared_database_name(config.database.name_prefix, registry.repository_key, base_branch)
