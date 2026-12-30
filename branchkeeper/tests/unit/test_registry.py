import re
import sqlite3
import stat
from datetime import UTC

import pytest

from branchkeeper.exceptions import RegistryConflict, RegistryError, RegistryNotInitialized
from branchkeeper.git.detector import worktree_key
from branchkeeper.git.repository import GitRepository
from branchkeeper.services.registry import (
    STATE_SUBDIRECTORIES,
    Registry,
    registry_path,
    state_dir,
)
from branchkeeper.types import (
    Attachment,
    BranchIdentity,
    BranchStatus,
    CreatedFrom,
    DatabaseKind,
    DatabaseStatus,
)


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


@pytest.fixture
def path(tmp_path):
    common_dir = tmp_path / "git-common-dir"
    common_dir.mkdir()
    return registry_path(common_dir)


@pytest.fixture
def registry(path):
    with Registry.initialize(path) as registry:
        yield registry


def identity(registry, branch="feature/a", worktree="wt1", commit="c0ffee"):
    return BranchIdentity(
        repository_key=registry.repository_key,
        worktree_key=worktree,
        worktree_path=f"/work/{worktree}",
        branch_name=branch,
        commit=commit,
    )


def shared(registry, name="bk_main", base_branch="main"):
    return registry.insert_database(
        database_name=name,
        kind=DatabaseKind.SHARED,
        base_branch=base_branch,
        created_from=CreatedFrom.EMPTY,
        status=DatabaseStatus.LIVE,
    )


def owned(registry, name="bk_feature_a", worktree="wt1", branch="feature/a", **extra):
    return registry.insert_database(
        database_name=name,
        kind=DatabaseKind.OWNED,
        worktree_key=worktree,
        owner_branch=branch,
        created_from=CreatedFrom.CLONE,
        status=DatabaseStatus.PENDING,
        **extra,
    )


# State directory and file


def test_registry_lives_in_the_state_directory(tmp_path):
    common = tmp_path / ".git"
    assert state_dir(common) == common / "branchkeeper"
    assert registry_path(common) == common / "branchkeeper" / "registry.sqlite3"


def test_initialize_creates_owner_only_directories_and_file(path):
    Registry.initialize(path).close()
    assert mode(path.parent) == 0o700
    for name in STATE_SUBDIRECTORIES:
        assert mode(path.parent / name) == 0o700
    assert mode(path) & (stat.S_IRWXG | stat.S_IRWXO) == 0


def test_initialize_tightens_an_existing_state_directory(path):
    path.parent.mkdir(mode=0o755)
    path.parent.chmod(0o755)
    Registry.initialize(path).close()
    assert mode(path.parent) == 0o700


def test_wal_files_are_owner_only(registry, path):
    shared(registry)
    wal = path.with_name(path.name + "-wal")
    assert wal.exists()
    assert mode(wal) & (stat.S_IRWXG | stat.S_IRWXO) == 0


def test_initialize_generates_a_repository_key_once(path):
    with Registry.initialize(path) as first:
        key = first.repository_key
    assert re.fullmatch(r"[0-9a-f]{32}", key)
    with Registry.initialize(path) as second:
        assert second.repository_key == key


def test_open_missing_registry_reports_not_initialized_and_creates_nothing(path):
    for readonly in (True, False):
        with pytest.raises(RegistryNotInitialized):
            Registry.open(path, readonly=readonly)
    assert not path.parent.exists()


def test_open_empty_file_reports_not_initialized(path):
    path.parent.mkdir()
    path.touch()
    with pytest.raises(RegistryNotInitialized):
        Registry.open(path, readonly=True)


def test_open_corrupt_file_reports_registry_error(path):
    path.parent.mkdir()
    path.write_bytes(b"this is not a SQLite database" * 100)
    with pytest.raises(RegistryError) as excinfo:
        Registry.open(path)
    assert "not a readable registry" in str(excinfo.value)


def test_open_other_schema_version_is_refused(registry, path):
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 99")
    connection.close()
    with pytest.raises(RegistryError) as excinfo:
        Registry.open(path)
    assert "schema version 99" in str(excinfo.value)
    assert "branchkeeper init" in excinfo.value.hint


def test_initialize_never_creates_the_git_directory(tmp_path):
    with pytest.raises(RegistryError) as excinfo:
        Registry.initialize(registry_path(tmp_path / "missing" / ".git"))
    assert "does not exist" in str(excinfo.value)
    assert not (tmp_path / "missing").exists()


def test_path_with_special_characters_opens_read_only(tmp_path):
    common_dir = tmp_path / "my repo #1?" / ".git"
    common_dir.mkdir(parents=True)
    path = registry_path(common_dir)
    Registry.initialize(path).close()
    with Registry.open(path, readonly=True) as registry:
        assert registry.repository_key


# Read-only access


def test_read_only_registry_reads_but_refuses_writes(registry, path):
    database = shared(registry)
    with Registry.open(path, readonly=True) as reader:
        assert reader.get_database(database.id) == database
        with pytest.raises(RegistryError):
            reader.update_database_status(database.id, DatabaseStatus.FAILED)


def test_reader_is_not_blocked_by_a_write_in_progress(registry, path):
    database = shared(registry)
    writer = sqlite3.connect(path, isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("UPDATE databases SET status = 'FAILED'")
    try:
        with Registry.open(path, readonly=True) as reader:
            assert reader.get_database(database.id).status == DatabaseStatus.LIVE
    finally:
        writer.execute("ROLLBACK")
        writer.close()


# Databases


def test_shared_database_round_trip(registry):
    database = shared(registry)
    assert database.repository_key == registry.repository_key
    assert database.kind is DatabaseKind.SHARED
    assert database.base_branch == "main"
    assert database.worktree_key is None
    assert database.status is DatabaseStatus.LIVE
    assert database.created_from is CreatedFrom.EMPTY
    assert database.created_at.tzinfo == UTC
    assert database.last_activated_at is None
    assert registry.get_shared_database("main") == database
    assert registry.get_shared_database("develop") is None


def test_owned_fork_records_its_source(registry):
    source = shared(registry)
    state = {"notes": ["0001_initial", "0002_note_tags"]}
    fork = owned(registry, source_database_id=source.id, source_migration_state=state)
    assert fork.kind is DatabaseKind.OWNED
    assert fork.owner_branch == "feature/a"
    assert fork.source_database_id == source.id
    assert fork.source_migration_state == state
    assert registry.get_database(fork.id) == fork


def test_update_database_status(registry):
    database = owned(registry)
    updated = registry.update_database_status(database.id, DatabaseStatus.LIVE)
    assert updated.status is DatabaseStatus.LIVE
    assert registry.get_database(database.id).status is DatabaseStatus.LIVE


def test_update_status_of_missing_database_fails(registry):
    with pytest.raises(RegistryError):
        registry.update_database_status(999, DatabaseStatus.LIVE)


def test_duplicate_database_name_is_rejected(registry):
    shared(registry, name="bk_same")
    with pytest.raises(RegistryConflict):
        owned(registry, name="bk_same")


def test_second_shared_database_for_one_base_branch_is_rejected(registry):
    shared(registry, name="bk_main_1")
    with pytest.raises(RegistryConflict):
        shared(registry, name="bk_main_2")
    shared(registry, name="bk_develop", base_branch="develop")


def test_second_owned_database_for_one_branch_and_worktree_is_rejected(registry):
    owned(registry, name="bk_a_1")
    with pytest.raises(RegistryConflict):
        owned(registry, name="bk_a_2")
    owned(registry, name="bk_a_other_worktree", worktree="wt2")
    owned(registry, name="bk_b", branch="feature/b")


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": DatabaseKind.SHARED},
        {"kind": DatabaseKind.SHARED, "base_branch": "main", "worktree_key": "wt1"},
        {"kind": DatabaseKind.OWNED, "worktree_key": "wt1"},
        {"kind": DatabaseKind.OWNED, "worktree_key": "wt1", "owner_branch": "a", "base_branch": "main"},
    ],
)
def test_kind_specific_columns_are_enforced(registry, fields):
    with pytest.raises(RegistryConflict):
        registry.insert_database(
            database_name="bk_x", created_from=CreatedFrom.EMPTY, status=DatabaseStatus.LIVE, **fields
        )


def test_unknown_status_value_is_rejected(registry):
    with pytest.raises(ValueError):
        registry.insert_database(
            database_name="bk_x",
            kind=DatabaseKind.SHARED,
            base_branch="main",
            created_from=CreatedFrom.EMPTY,
            status="ALIVE",
        )


# Branches


def test_branch_round_trip(registry):
    database = shared(registry)
    branch = registry.upsert_branch(
        identity(registry), database_id=database.id, attachment=Attachment.SHARED
    )
    assert branch.branch_name == "feature/a"
    assert branch.worktree_key == "wt1"
    assert branch.database_id == database.id
    assert branch.attachment is Attachment.SHARED
    assert branch.isolate is False
    assert branch.last_commit == "c0ffee"
    assert branch.status is BranchStatus.PRESENT
    assert branch.last_activated_at is None
    assert registry.get_branch("wt1", "feature/a") == branch
    assert registry.get_branch("wt2", "feature/a") is None


def test_upsert_updates_one_record_per_branch_and_worktree(registry):
    main = shared(registry)
    first = registry.upsert_branch(identity(registry), database_id=main.id, attachment="shared")
    fork = owned(registry)
    second = registry.upsert_branch(
        identity(registry, commit="beef"),
        database_id=fork.id,
        attachment=Attachment.OWNED,
        migration_fingerprint="sha256:abc",
        activated=True,
    )
    assert second.id == first.id
    assert second.created_at == first.created_at
    assert (second.database_id, second.attachment) == (fork.id, Attachment.OWNED)
    assert second.last_commit == "beef"
    assert second.last_activated_at is not None
    assert second.last_seen_at >= first.last_seen_at


def test_same_branch_in_two_worktrees_has_two_records(registry):
    main = shared(registry)
    one = registry.upsert_branch(identity(registry, worktree="wt1"), database_id=main.id, attachment="shared")
    two = registry.upsert_branch(identity(registry, worktree="wt2"), database_id=main.id, attachment="shared")
    assert one.id != two.id


def test_isolate_is_sticky_until_cleared(registry):
    main = shared(registry)
    branch = identity(registry)
    registry.upsert_branch(branch, database_id=main.id, attachment="shared", isolate=True)
    assert registry.upsert_branch(branch, database_id=main.id, attachment="shared").isolate is True
    cleared = registry.upsert_branch(branch, database_id=main.id, attachment="shared", isolate=False)
    assert cleared.isolate is False


def test_fingerprint_and_activation_are_kept_when_not_given(registry):
    main = shared(registry)
    branch = identity(registry)
    first = registry.upsert_branch(
        branch, database_id=main.id, attachment="shared", migration_fingerprint="sha256:a", activated=True
    )
    later = registry.upsert_branch(branch, database_id=main.id, attachment="shared")
    assert later.migration_fingerprint == "sha256:a"
    assert later.last_activated_at == first.last_activated_at


def test_branch_for_missing_database_is_rejected(registry):
    with pytest.raises(RegistryConflict):
        registry.upsert_branch(identity(registry), database_id=999, attachment="shared")


def test_identity_from_another_repository_is_rejected(registry):
    main = shared(registry)
    foreign = BranchIdentity("someone-else", "wt1", "/work", "main", None)
    with pytest.raises(RegistryError):
        registry.upsert_branch(foreign, database_id=main.id, attachment="shared")


# Worktrees


def test_active_branch_per_worktree(registry):
    main = shared(registry)
    a = registry.upsert_branch(identity(registry, branch="a"), database_id=main.id, attachment="shared")
    b = registry.upsert_branch(identity(registry, branch="b"), database_id=main.id, attachment="shared")

    worktree = registry.set_active_branch("wt1", "/work/wt1", a.id)
    assert worktree.active_branch_id == a.id
    assert str(worktree.path) == "/work/wt1"

    updated = registry.set_active_branch("wt1", "/work/wt1", b.id)
    assert registry.get_worktree("wt1") == updated
    assert updated.active_branch_id == b.id
    assert registry.get_worktree("wt2") is None


# Worktrees of one clone


def test_two_worktrees_of_one_clone_share_one_registry(git_repo, tmp_path):
    worktree = git_repo.add_worktree(tmp_path / "wt", "feature/a")
    main_repo, linked_repo = GitRepository(git_repo.path), GitRepository(worktree.path)
    path = registry_path(main_repo.git_common_dir())
    assert registry_path(linked_repo.git_common_dir()) == path

    with Registry.initialize(path) as from_main:
        database = shared(from_main)
        branch = BranchIdentity(
            from_main.repository_key,
            worktree_key(worktree.path),
            worktree.path,
            "feature/a",
            None,
        )
        from_main.upsert_branch(branch, database_id=database.id, attachment="shared")

    with Registry.open(registry_path(linked_repo.git_common_dir()), readonly=True) as from_linked:
        assert from_linked.repository_key == from_main.repository_key
        assert from_linked.get_branch(worktree_key(worktree.path), "feature/a").database_id == database.id
