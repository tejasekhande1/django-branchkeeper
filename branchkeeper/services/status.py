from dataclasses import dataclass, field
from pathlib import Path

from branchkeeper.conf import inactive_reason, load_config
from branchkeeper.database.connections import resolve
from branchkeeper.exceptions import BranchKeeperError, RegistryNotInitialized
from branchkeeper.git.detector import worktree_key
from branchkeeper.git.repository import GitRepository
from branchkeeper.services.registry import Registry, registry_path

CONFIGURE_CALL = "DATABASES = branchkeeper.configure_databases(DATABASES, ...)"


@dataclass(frozen=True)
class Status:
    repository_root: Path
    remote: str | None
    worktree_key: str
    branch: str | None  # None on a detached HEAD outside a rebase
    commit: str | None
    operation: str | None  # Git operation in progress
    registry_path: Path
    repository_key: str | None  # None when not initialized
    inactive_reason: str | None
    alias: str
    settings_database: str | None  # NAME this process's settings use
    current_database: str | None  # what the resolver gives for the branch now
    current_from_record: bool
    warnings: list[str] = field(default_factory=list)


def collect_status(raw_config, *, debug, base_dir, databases, process_resolution):
    """Read-only summary of the current branch and its database.

    ``databases`` is this process's ``settings.DATABASES`` and
    ``process_resolution`` what ``configure_databases()`` decided at startup.
    """
    config = load_config(raw_config)
    repo = GitRepository(base_dir)
    root, common_dir = repo.locate()
    branch = repo.current_branch() or repo.rebase_head_name()
    operation = repo.operation_in_progress()
    path = registry_path(common_dir)
    alias = config.database.alias
    reason = inactive_reason(config, debug)
    warnings = []

    repository_key = None
    try:
        with Registry.open(path, readonly=True) as registry:
            repository_key = registry.repository_key
    except RegistryNotInitialized:
        warnings.append("BranchKeeper is not initialized; run `python manage.py branchkeeper init`.")

    if reason is not None:
        warnings.append(f"BranchKeeper is inactive ({reason}); DATABASES is used as configured.")
    if operation is not None:
        warnings.append(f"A {operation} is in progress; sync refuses to run until it is finished.")

    current = None
    if reason is None and repository_key is not None:
        try:
            current = resolve(raw_config, debug=debug, base_dir=base_dir)
        except BranchKeeperError as error:
            warnings.append(f"No database can be resolved for this branch: {error.message}")

    settings_database = databases.get(alias, {}).get("NAME")
    if current is not None:
        if process_resolution is None:
            warnings.append(
                f"settings.py does not call branchkeeper.configure_databases(), so this "
                f"process uses {settings_database!r} instead of {current.database_name!r}."
            )
        elif settings_database != current.database_name:
            warnings.append(
                f"This process uses {settings_database!r}, but {current.branch_name} now "
                f"resolves to {current.database_name!r}. Restart long-running processes "
                "such as runserver after switching branches."
            )

    return Status(
        repository_root=root,
        remote=repo.remote_identity(),
        worktree_key=worktree_key(root),
        branch=branch,
        commit=repo.current_commit(),
        operation=operation,
        registry_path=path,
        repository_key=repository_key,
        inactive_reason=reason,
        alias=alias,
        settings_database=settings_database,
        current_database=current.database_name if current else None,
        current_from_record=bool(current and current.from_branch_record),
        warnings=warnings,
    )
