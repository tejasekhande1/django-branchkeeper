import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from branchkeeper.exceptions import RegistryConflict, RegistryError, RegistryNotInitialized
from branchkeeper.services.registry_schema import SCHEMA_VERSION, STATEMENTS
from branchkeeper.types import (
    Attachment,
    BranchRecord,
    BranchStatus,
    CreatedFrom,
    DatabaseKind,
    DatabaseRecord,
    DatabaseStatus,
    WorktreeRecord,
)

STATE_DIR_NAME = "branchkeeper"
REGISTRY_FILENAME = "registry.sqlite3"
STATE_SUBDIRECTORIES = ("snapshots", "logs", "processes")
BUSY_TIMEOUT_SECONDS = 5


def state_dir(common_dir):
    """BranchKeeper's local state, inside the Git directory shared by all worktrees."""
    return Path(common_dir) / STATE_DIR_NAME


def registry_path(common_dir):
    return state_dir(common_dir) / REGISTRY_FILENAME


def ensure_state_dir(path):
    """Create the state directory and its subdirectories, accessible only by the owner."""
    path = Path(path)
    if not path.parent.is_dir():
        # The parent is the Git common directory; never create it.
        raise RegistryError(f"The Git directory {path.parent} does not exist.")
    for directory in (path, *(path / name for name in STATE_SUBDIRECTORIES)):
        directory.mkdir(mode=0o700, exist_ok=True)
        # mkdir's mode is reduced by the umask and ignored for existing directories.
        os.chmod(directory, 0o700)
    return path


def utc_now():
    return datetime.now(UTC)


def _to_text(moment):
    return moment.isoformat() if moment is not None else None


def _from_text(text):
    return datetime.fromisoformat(text) if text is not None else None


class Registry:
    """Branch-to-database mappings, stored in a SQLite file under the Git common directory.

    Not the Django ORM: ``configure_databases()`` reads the registry while
    settings are still being defined.
    """

    def __init__(self, connection, path, *, readonly):
        self._connection = connection
        self.path = Path(path)
        self.readonly = readonly
        self.repository_key = self._meta("repository_key")
        if self.repository_key is None:
            raise RegistryNotInitialized(f"The registry at {self.path} has no repository key.")

    @classmethod
    def initialize(cls, path):
        """Create the registry at ``path`` if needed and return it open for writing.

        Safe to call again: an existing registry keeps its repository key.
        """
        path = Path(path)
        ensure_state_dir(path.parent)
        try:
            # Created here so the file starts owner-only; SQLite gives the
            # -wal and -shm files the same mode.
            os.close(os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            pass
        connection = cls._connect(path, readonly=False)
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("BEGIN IMMEDIATE")
            try:
                if connection.execute("PRAGMA user_version").fetchone()[0] == 0:
                    for statement in STATEMENTS:
                        connection.execute(statement)
                    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION:d}")
                connection.executemany(
                    "INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)",
                    [("repository_key", uuid.uuid4().hex), ("created_at", _to_text(utc_now()))],
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
        finally:
            connection.close()
        return cls.open(path)

    @classmethod
    def open(cls, path, *, readonly=False):
        """Open an existing registry. Never creates one, even with ``readonly=False``."""
        path = Path(path)
        if not path.is_file():
            raise RegistryNotInitialized(f"No BranchKeeper registry at {path}.")
        connection = cls._connect(path, readonly=readonly)
        try:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                raise RegistryNotInitialized(f"The registry at {path} was never initialized.")
            if version != SCHEMA_VERSION:
                raise RegistryError(
                    f"The registry at {path} has schema version {version}; "
                    f"this version of BranchKeeper expects {SCHEMA_VERSION}.",
                    hint=f"Delete {path.parent} and run `python manage.py branchkeeper init`.",
                )
            return cls(connection, path, readonly=readonly)
        except sqlite3.DatabaseError as error:
            connection.close()
            raise RegistryError(f"{path} is not a readable registry: {error}") from error
        except BaseException:
            connection.close()
            raise

    @staticmethod
    def _connect(path, *, readonly):
        if readonly:
            uri = f"{Path(path).absolute().as_uri()}?mode=ro"
            connection = sqlite3.connect(
                uri, uri=True, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None
            )
        else:
            connection = sqlite3.connect(path, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def close(self):
        self._connection.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    @contextmanager
    def _write(self):
        if self.readonly:
            raise RegistryError(f"The registry at {self.path} was opened read-only.")
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield self._connection
        except sqlite3.IntegrityError as error:
            self._connection.execute("ROLLBACK")
            raise RegistryConflict(f"The registry rejected the change: {error}.") from error
        except BaseException:
            self._connection.execute("ROLLBACK")
            raise
        else:
            self._connection.execute("COMMIT")

    def _fetch_one(self, query, params):
        return self._connection.execute(query, params).fetchone()

    def _meta(self, key):
        row = self._fetch_one("SELECT value FROM meta WHERE key = ?", (key,))
        return row["value"] if row else None

    # Databases

    def insert_database(
        self,
        *,
        database_name,
        kind,
        created_from,
        status,
        base_branch=None,
        worktree_key=None,
        owner_branch=None,
        source_database_id=None,
        source_migration_state=None,
    ):
        with self._write() as connection:
            cursor = connection.execute(
                """
                INSERT INTO databases (
                    repository_key, database_name, kind, base_branch, worktree_key,
                    owner_branch, source_database_id, source_migration_state,
                    created_from, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.repository_key,
                    database_name,
                    DatabaseKind(kind),
                    base_branch,
                    worktree_key,
                    owner_branch,
                    source_database_id,
                    _dump_json(source_migration_state),
                    CreatedFrom(created_from),
                    DatabaseStatus(status),
                    _to_text(utc_now()),
                ),
            )
        return self.get_database(cursor.lastrowid)

    def get_database(self, database_id):
        row = self._fetch_one(
            "SELECT * FROM databases WHERE id = ? AND repository_key = ?",
            (database_id, self.repository_key),
        )
        return _database_record(row) if row else None

    def get_shared_database(self, base_branch):
        row = self._fetch_one(
            "SELECT * FROM databases WHERE kind = 'shared' AND repository_key = ? AND base_branch = ?",
            (self.repository_key, base_branch),
        )
        return _database_record(row) if row else None

    def update_database_status(self, database_id, status):
        with self._write() as connection:
            cursor = connection.execute(
                "UPDATE databases SET status = ? WHERE id = ? AND repository_key = ?",
                (DatabaseStatus(status), database_id, self.repository_key),
            )
            if cursor.rowcount == 0:
                raise RegistryError(f"No database record with id {database_id}.")
        return self.get_database(database_id)

    # Branches

    def get_branch(self, worktree_key, branch_name):
        row = self._fetch_one(
            """
            SELECT * FROM branches
            WHERE repository_key = ? AND worktree_key = ? AND branch_name = ?
            """,
            (self.repository_key, worktree_key, branch_name),
        )
        return _branch_record(row) if row else None

    def upsert_branch(
        self,
        identity,
        *,
        database_id,
        attachment,
        isolate=None,
        migration_fingerprint=None,
        status=BranchStatus.PRESENT,
        activated=False,
    ):
        """Create or update the record for ``identity``.

        ``isolate`` and ``migration_fingerprint`` keep their stored value when
        ``None``, so the sticky isolate flag is only cleared by passing False.
        ``activated=True`` stamps ``last_activated_at``.
        """
        if identity.repository_key != self.repository_key:
            raise RegistryError(
                f"Identity for repository {identity.repository_key} does not belong "
                f"to the registry of repository {self.repository_key}."
            )
        now = _to_text(utc_now())
        with self._write() as connection:
            connection.execute(
                """
                INSERT INTO branches (
                    repository_key, worktree_key, branch_name, database_id, attachment,
                    isolate, last_commit, migration_fingerprint, status,
                    created_at, last_activated_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, COALESCE(?, 0), ?, ?, ?, ?, ?, ?)
                ON CONFLICT (repository_key, worktree_key, branch_name) DO UPDATE SET
                    database_id = excluded.database_id,
                    attachment = excluded.attachment,
                    isolate = COALESCE(?, branches.isolate),
                    last_commit = excluded.last_commit,
                    migration_fingerprint = COALESCE(
                        excluded.migration_fingerprint, branches.migration_fingerprint
                    ),
                    status = excluded.status,
                    last_activated_at = COALESCE(
                        excluded.last_activated_at, branches.last_activated_at
                    ),
                    last_seen_at = excluded.last_seen_at
                """,
                (
                    self.repository_key,
                    identity.worktree_key,
                    identity.branch_name,
                    database_id,
                    Attachment(attachment),
                    isolate,
                    identity.commit,
                    migration_fingerprint,
                    BranchStatus(status),
                    now,
                    now if activated else None,
                    now,
                    isolate,
                ),
            )
        return self.get_branch(identity.worktree_key, identity.branch_name)

    # Worktrees

    def get_worktree(self, worktree_key):
        row = self._fetch_one(
            "SELECT * FROM worktrees WHERE worktree_key = ? AND repository_key = ?",
            (worktree_key, self.repository_key),
        )
        return _worktree_record(row) if row else None

    def set_active_branch(self, worktree_key, path, branch_id):
        """Record ``branch_id`` as the branch last activated in this worktree."""
        with self._write() as connection:
            connection.execute(
                """
                INSERT INTO worktrees (worktree_key, repository_key, path, active_branch_id, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (worktree_key) DO UPDATE SET
                    path = excluded.path,
                    active_branch_id = excluded.active_branch_id,
                    updated_at = excluded.updated_at
                """,
                (worktree_key, self.repository_key, str(path), branch_id, _to_text(utc_now())),
            )
        return self.get_worktree(worktree_key)


def _dump_json(value):
    return json.dumps(value, sort_keys=True) if value is not None else None


def _load_json(text):
    return json.loads(text) if text is not None else None


def _database_record(row):
    return DatabaseRecord(
        id=row["id"],
        repository_key=row["repository_key"],
        database_name=row["database_name"],
        kind=DatabaseKind(row["kind"]),
        base_branch=row["base_branch"],
        worktree_key=row["worktree_key"],
        owner_branch=row["owner_branch"],
        source_database_id=row["source_database_id"],
        source_migration_state=_load_json(row["source_migration_state"]),
        created_from=CreatedFrom(row["created_from"]),
        status=DatabaseStatus(row["status"]),
        hibernation_snapshot_id=row["hibernation_snapshot_id"],
        size_bytes=row["size_bytes"],
        created_at=_from_text(row["created_at"]),
        last_activated_at=_from_text(row["last_activated_at"]),
    )


def _branch_record(row):
    return BranchRecord(
        id=row["id"],
        repository_key=row["repository_key"],
        worktree_key=row["worktree_key"],
        branch_name=row["branch_name"],
        database_id=row["database_id"],
        attachment=Attachment(row["attachment"]),
        isolate=bool(row["isolate"]),
        last_commit=row["last_commit"],
        migration_fingerprint=row["migration_fingerprint"],
        status=BranchStatus(row["status"]),
        created_at=_from_text(row["created_at"]),
        last_activated_at=_from_text(row["last_activated_at"]),
        last_seen_at=_from_text(row["last_seen_at"]),
    )


def _worktree_record(row):
    return WorktreeRecord(
        worktree_key=row["worktree_key"],
        repository_key=row["repository_key"],
        path=Path(row["path"]),
        active_branch_id=row["active_branch_id"],
        updated_at=_from_text(row["updated_at"]),
    )
