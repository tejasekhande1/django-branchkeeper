import pytest

from branchkeeper.exceptions import BranchKeeperInactive, NotAGitRepository
from branchkeeper.services.initialize import initialize
from branchkeeper.services.registry import Registry, registry_path, state_dir


def init(repo, config=None, debug=True, base_dir=None):
    return initialize(config or {}, debug=debug, base_dir=base_dir or repo.path)


def test_init_creates_the_registry(git_repo):
    result = init(git_repo)
    common_dir = git_repo.path.resolve() / ".git"
    assert result.created is True
    assert result.registry_path == registry_path(common_dir)
    with Registry.open(result.registry_path, readonly=True) as registry:
        assert registry.repository_key == result.repository_key


def test_init_twice_keeps_the_repository_key(git_repo):
    first = init(git_repo)
    second = init(git_repo)
    assert second.created is False
    assert second.repository_key == first.repository_key


def test_init_from_a_linked_worktree_uses_the_shared_registry(git_repo, tmp_path):
    first = init(git_repo)
    linked = git_repo.add_worktree(tmp_path / "wt", "feature/a")
    second = init(linked)
    assert second.registry_path == first.registry_path
    assert second.repository_key == first.repository_key


def test_init_refuses_with_debug_off_and_creates_nothing(git_repo):
    with pytest.raises(BranchKeeperInactive) as excinfo:
        init(git_repo, debug=False)
    assert "DEBUG is off" in str(excinfo.value)
    assert "ALLOW_WITHOUT_DEBUG" in excinfo.value.hint
    assert not state_dir(git_repo.path / ".git").exists()


def test_init_refuses_when_disabled(git_repo):
    with pytest.raises(BranchKeeperInactive) as excinfo:
        init(git_repo, config={"ENABLED": False})
    assert "ENABLED" in excinfo.value.hint


def test_init_runs_with_debug_off_when_overridden(git_repo):
    assert init(git_repo, config={"ALLOW_WITHOUT_DEBUG": True}, debug=False).created


def test_init_outside_a_repository(git_env, tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    with pytest.raises(NotAGitRepository):
        initialize({}, debug=True, base_dir=tmp_path)


def test_default_snapshot_directory_is_in_the_state_directory(git_repo):
    result = init(git_repo)
    assert result.snapshot_dir == state_dir(git_repo.path.resolve() / ".git") / "snapshots"
    assert result.warnings == []


def test_relative_snapshot_directory_resolves_against_the_repository_root(git_repo):
    subdirectory = git_repo.path / "project"
    subdirectory.mkdir()
    result = init(git_repo, config={"SNAPSHOT": {"DIRECTORY": "var/snapshots"}}, base_dir=subdirectory)
    assert result.snapshot_dir == git_repo.path.resolve() / "var" / "snapshots"
    assert result.snapshot_dir.is_dir()


def test_snapshot_directory_in_the_working_tree_warns_unless_ignored(git_repo):
    config = {"SNAPSHOT": {"DIRECTORY": "var/snapshots"}}
    [warning] = init(git_repo, config=config).warnings
    assert "not ignored by Git" in warning

    git_repo.commit_file(".gitignore", "/var/\n", "ignore var")
    assert init(git_repo, config=config).warnings == []


def test_snapshot_directory_outside_the_working_tree_does_not_warn(git_repo, tmp_path):
    outside = tmp_path / "elsewhere" / "snapshots"
    result = init(git_repo, config={"SNAPSHOT": {"DIRECTORY": str(outside)}})
    assert result.snapshot_dir == outside
    assert result.warnings == []
