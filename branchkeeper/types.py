from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path

# Enum values are stored in the registry. Renaming one needs a registry
# schema change.


class DatabaseKind(StrEnum):
    SHARED = "shared"
    OWNED = "owned"


class DatabaseStatus(StrEnum):
    # Registry row written, database not created yet. Lets a crash between
    # CREATE DATABASE and the registry update leave a trace.
    PENDING = "PENDING"
    LIVE = "LIVE"
    HIBERNATED = "HIBERNATED"
    FAILED = "FAILED"
    DELETED = "DELETED"


class Attachment(StrEnum):
    SHARED = "shared"
    OWNED = "owned"


class BranchStatus(StrEnum):
    PRESENT = "present"
    DELETED_IN_GIT = "deleted_in_git"  # set by reclaim once the branch is gone


class CreatedFrom(StrEnum):
    EMPTY = "empty"
    TEMPLATE = "template"
    CLONE = "clone"
    DUMP = "dump"
    SNAPSHOT = "snapshot"


class SnapshotPurpose(StrEnum):
    MANUAL = "manual"
    PRE_BREAKING = "pre_breaking"
    HIBERNATION = "hibernation"
    RECOVERY = "recovery"


class Compatibility(StrEnum):
    ADDITIVE = "additive"
    BREAKING = "breaking"


class OperationStatus(StrEnum):
    PENDING = "PENDING"
    LOCKED = "LOCKED"
    ASSIGNED = "ASSIGNED"
    CLONING = "CLONING"
    CLONED = "CLONED"
    WAKING = "WAKING"
    DATABASE_RESOLVED = "DATABASE_RESOLVED"
    BACKUP_RUNNING = "BACKUP_RUNNING"
    BACKUP_COMPLETED = "BACKUP_COMPLETED"
    MIGRATING = "MIGRATING"
    MIGRATED = "MIGRATED"
    VERIFYING = "VERIFYING"
    HIBERNATING = "HIBERNATING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"
    RECOVERED = "RECOVERED"


@dataclass(frozen=True, slots=True)
class RepositoryInfo:
    root: Path
    common_dir: Path
    remote: str | None  # normalized, for display only


@dataclass(frozen=True, slots=True)
class BranchIdentity:
    repository_key: str
    worktree_key: str
    worktree_path: Path
    branch_name: str
    commit: str | None  # None on a branch with no commits yet


@dataclass(frozen=True, slots=True)
class DatabaseRecord:
    id: int
    repository_key: str
    database_name: str
    kind: DatabaseKind
    base_branch: str | None  # shared only
    worktree_key: str | None  # owned only
    owner_branch: str | None  # owned only
    source_database_id: int | None  # forks only
    source_migration_state: object  # forks only; JSON-compatible
    created_from: CreatedFrom
    status: DatabaseStatus
    hibernation_snapshot_id: int | None
    size_bytes: int | None
    created_at: datetime
    last_activated_at: datetime | None


@dataclass(frozen=True, slots=True)
class BranchRecord:
    id: int
    repository_key: str
    worktree_key: str
    branch_name: str
    database_id: int
    attachment: Attachment
    isolate: bool
    last_commit: str | None
    migration_fingerprint: str | None
    status: BranchStatus
    created_at: datetime
    last_activated_at: datetime | None
    last_seen_at: datetime


@dataclass(frozen=True, slots=True)
class WorktreeRecord:
    worktree_key: str
    repository_key: str
    path: Path
    active_branch_id: int | None
    updated_at: datetime
