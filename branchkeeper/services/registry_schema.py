# Schema of the local registry, versioned with PRAGMA user_version.
#
# Until the first PyPI release, edit version 1 in place and delete local
# registries (<git-common-dir>/branchkeeper/registry.sqlite3) after a change.
# From the first release on, never edit a released version: add a numbered,
# forward-only upgrade step and raise SCHEMA_VERSION.

from branchkeeper.types import (
    Attachment,
    BranchStatus,
    CreatedFrom,
    DatabaseKind,
    DatabaseStatus,
)

SCHEMA_VERSION = 1


def _one_of(column, enum):
    values = ", ".join(f"'{member.value}'" for member in enum)
    return f"CHECK ({column} IN ({values}))"


SCHEMA = f"""
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS databases (
    id INTEGER PRIMARY KEY,
    repository_key TEXT NOT NULL,
    database_name TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL {_one_of("kind", DatabaseKind)},
    base_branch TEXT,
    worktree_key TEXT,
    owner_branch TEXT,
    source_database_id INTEGER REFERENCES databases (id),
    source_migration_state TEXT,
    created_from TEXT NOT NULL {_one_of("created_from", CreatedFrom)},
    status TEXT NOT NULL {_one_of("status", DatabaseStatus)},
    hibernation_snapshot_id INTEGER,
    size_bytes INTEGER,
    created_at TEXT NOT NULL,
    last_activated_at TEXT,
    CHECK (
        (kind = 'shared' AND base_branch IS NOT NULL
            AND worktree_key IS NULL AND owner_branch IS NULL)
        OR (kind = 'owned' AND base_branch IS NULL
            AND worktree_key IS NOT NULL AND owner_branch IS NOT NULL)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS databases_one_shared_per_base_branch
    ON databases (repository_key, base_branch) WHERE kind = 'shared';

CREATE UNIQUE INDEX IF NOT EXISTS databases_one_owned_per_branch_and_worktree
    ON databases (repository_key, worktree_key, owner_branch) WHERE kind = 'owned';

CREATE TABLE IF NOT EXISTS branches (
    id INTEGER PRIMARY KEY,
    repository_key TEXT NOT NULL,
    worktree_key TEXT NOT NULL,
    branch_name TEXT NOT NULL,
    database_id INTEGER NOT NULL REFERENCES databases (id),
    attachment TEXT NOT NULL {_one_of("attachment", Attachment)},
    isolate INTEGER NOT NULL DEFAULT 0 CHECK (isolate IN (0, 1)),
    last_commit TEXT,
    migration_fingerprint TEXT,
    status TEXT NOT NULL {_one_of("status", BranchStatus)},
    created_at TEXT NOT NULL,
    last_activated_at TEXT,
    last_seen_at TEXT NOT NULL,
    UNIQUE (repository_key, worktree_key, branch_name)
);

CREATE TABLE IF NOT EXISTS worktrees (
    worktree_key TEXT PRIMARY KEY,
    repository_key TEXT NOT NULL,
    path TEXT NOT NULL,
    active_branch_id INTEGER REFERENCES branches (id) ON DELETE SET NULL,
    updated_at TEXT NOT NULL
);
"""

STATEMENTS = [statement.strip() for statement in SCHEMA.split(";") if statement.strip()]
