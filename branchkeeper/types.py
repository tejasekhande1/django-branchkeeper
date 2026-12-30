from dataclasses import dataclass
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
