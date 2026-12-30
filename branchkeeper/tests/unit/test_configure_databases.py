import copy
import socket
import statistics
import subprocess
import sys
import time
import warnings

import pytest
from django.core.exceptions import ImproperlyConfigured

from branchkeeper import configure_databases, get_resolution
from branchkeeper.database.naming import owned_database_name, shared_database_name
from branchkeeper.git.detector import worktree_key
from branchkeeper.git.repository import GitRepository
from branchkeeper.services.registry import Registry, registry_path, state_dir
from branchkeeper.types import Attachment, BranchIdentity, CreatedFrom, DatabaseKind, DatabaseStatus

FALLBACK = "myproject"


def databases():
    return {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": FALLBACK,
            "HOST": "db.invalid",
            "OPTIONS": {"connect_timeout": 1},
            "TEST": {"NAME": "test_custom"},
        },
        "analytics": {"ENGINE": "django.db.backends.sqlite3", "NAME": "analytics.sqlite3"},
    }


def resolve(repo, config=None, debug=True):
    return configure_databases(databases(), config=config or {}, debug=debug, base_dir=repo.path)


def resolved_name(repo, **kwargs):
    return resolve(repo, **kwargs)["default"]["NAME"]


@pytest.fixture
def registry(git_repo):
    path = registry_path(GitRepository(git_repo.path).git_common_dir())
    with Registry.initialize(path) as registry:
        yield registry


def add_shared(registry, base_branch="main", name=None):
    return registry.insert_database(
        database_name=name or f"bk_shared_{base_branch}",
        kind=DatabaseKind.SHARED,
        base_branch=base_branch,
        created_from=CreatedFrom.EMPTY,
        status=DatabaseStatus.LIVE,
    )


def add_owned_branch(registry, worktree_path, branch, name):
    key = worktree_key(worktree_path)
    database = registry.insert_database(
        database_name=name,
        kind=DatabaseKind.OWNED,
        worktree_key=key,
        owner_branch=branch,
        created_from=CreatedFrom.CLONE,
        status=DatabaseStatus.LIVE,
    )
    identity = BranchIdentity(registry.repository_key, key, worktree_path, branch, None)
    registry.upsert_branch(identity, database_id=database.id, attachment=Attachment.OWNED)
    return database


def default_shared_name(registry, base_branch="main"):
    return shared_database_name("branchkeeper", registry.repository_key, base_branch)


# Returned unchanged


def test_disabled_returns_databases_unchanged(registry, git_repo):
    assert resolve(git_repo, config={"ENABLED": False}) == databases()
    assert get_resolution() is None


def test_debug_off_returns_databases_unchanged(registry, git_repo):
    assert resolve(git_repo, debug=False) == databases()


def test_debug_off_with_override_resolves(registry, git_repo):
    assert resolved_name(git_repo, config={"ALLOW_WITHOUT_DEBUG": True}, debug=False) != FALLBACK


def test_outside_a_repository_returns_databases_unchanged(git_env, tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    result = configure_databases(databases(), config={}, debug=True, base_dir=tmp_path)
    assert result == databases()


def test_not_initialized_returns_databases_unchanged_and_creates_nothing(git_repo):
    assert resolve(git_repo) == databases()
    assert not state_dir(git_repo.path / ".git").exists()


# Resolution


def test_branch_without_record_uses_computed_shared_name(registry, git_repo):
    git_repo.checkout("feature/a", create=True)
    assert resolved_name(git_repo) == default_shared_name(registry)
    resolution = get_resolution()
    assert resolution.branch_name == "feature/a"
    assert resolution.from_branch_record is False


def test_branch_without_record_uses_recorded_shared_database(registry, git_repo):
    add_shared(registry, name="bk_old_prefix_main")
    git_repo.checkout("feature/a", create=True)
    assert resolved_name(git_repo) == "bk_old_prefix_main"


def test_second_base_branch_uses_its_own_shared_database(registry, git_repo):
    config = {"DATABASE": {"SHARED_BRANCHES": ["main", "develop"]}}
    git_repo.checkout("develop", create=True)
    assert resolved_name(git_repo, config=config) == default_shared_name(registry, "develop")
    git_repo.checkout("feature/a", create=True)
    assert resolved_name(git_repo, config=config) == default_shared_name(registry, "main")


def test_custom_prefix_is_used_for_computed_names(registry, git_repo):
    name = resolved_name(git_repo, config={"DATABASE": {"NAME_PREFIX": "acme"}})
    assert name == shared_database_name("acme", registry.repository_key, "main")


def test_branch_with_record_uses_its_database(registry, git_repo):
    git_repo.checkout("feature/a", create=True)
    add_owned_branch(registry, git_repo.path, "feature/a", "bk_feature_a")
    assert resolved_name(git_repo) == "bk_feature_a"
    assert get_resolution().from_branch_record is True


def test_record_in_another_worktree_is_not_used(registry, git_repo, tmp_path):
    linked = git_repo.add_worktree(tmp_path / "wt", "feature/a")
    add_owned_branch(registry, linked.path, "feature/a", "bk_feature_a_linked")
    assert resolved_name(linked) == "bk_feature_a_linked"
    git_repo.checkout("feature/b", create=True)
    assert resolved_name(git_repo) == default_shared_name(registry)


def test_rebase_keeps_the_rebased_branch_database(registry, conflicting_repo):
    add_owned_branch(registry, conflicting_repo.path, "feature/x", "bk_feature_x")
    conflicting_repo.checkout("feature/x")
    assert conflicting_repo.attempt("rebase", "main").returncode != 0
    assert resolved_name(conflicting_repo) == "bk_feature_x"


def test_detached_head_is_refused_by_default(registry, git_repo):
    git_repo.git("switch", "--quiet", "--detach", "HEAD")
    with pytest.raises(ImproperlyConfigured) as excinfo:
        resolve(git_repo)
    assert "[detached-head]" in str(excinfo.value)


def test_detached_head_resolves_to_shared_when_allowed(registry, git_repo):
    git_repo.git("switch", "--quiet", "--detach", "HEAD")
    name = resolved_name(git_repo, config={"GIT": {"ALLOW_DETACHED_HEAD": True}})
    assert name == default_shared_name(registry)
    assert get_resolution().branch_name.startswith("detached/")


def test_subdirectory_base_dir_resolves_the_same(registry, git_repo):
    subdirectory = git_repo.path / "project"
    subdirectory.mkdir()
    git_repo.checkout("feature/a", create=True)
    add_owned_branch(registry, git_repo.path, "feature/a", "bk_feature_a")
    result = configure_databases(databases(), config={}, debug=True, base_dir=subdirectory)
    assert result["default"]["NAME"] == "bk_feature_a"


def test_hibernated_database_name_is_still_returned(registry, git_repo):
    git_repo.checkout("feature/a", create=True)
    database = add_owned_branch(registry, git_repo.path, "feature/a", "bk_feature_a")
    registry.update_database_status(database.id, DatabaseStatus.HIBERNATED)
    assert resolved_name(git_repo) == "bk_feature_a"


# Shape of the result


def test_input_is_not_mutated_and_only_name_changes(registry, git_repo):
    original = databases()
    snapshot = copy.deepcopy(original)
    result = configure_databases(original, config={}, debug=True, base_dir=git_repo.path)

    assert original == snapshot
    assert result is not original
    assert result["default"] is not original["default"]
    expected = copy.deepcopy(snapshot["default"])
    expected["NAME"] = default_shared_name(registry)
    assert result["default"] == expected
    assert result["default"]["TEST"] == {"NAME": "test_custom"}
    assert result["analytics"] == snapshot["analytics"]


def test_configured_alias_is_the_one_changed(registry, git_repo):
    result = resolve(git_repo, config={"DATABASE": {"ALIAS": "analytics"}})
    assert result["default"]["NAME"] == FALLBACK
    assert result["analytics"]["NAME"] == default_shared_name(registry)


# Errors


def test_unknown_alias_is_improperly_configured(registry, git_repo):
    with pytest.raises(ImproperlyConfigured) as excinfo:
        resolve(git_repo, config={"DATABASE": {"ALIAS": "replica"}})
    assert "'replica'" in str(excinfo.value)


def test_invalid_config_is_improperly_configured_even_with_debug_off(git_repo):
    with pytest.raises(ImproperlyConfigured) as excinfo:
        resolve(git_repo, config={"ENABLD": True}, debug=False)
    assert "did you mean 'ENABLED'" in str(excinfo.value)


def test_corrupt_registry_is_improperly_configured(git_repo):
    path = registry_path(git_repo.path / ".git")
    path.parent.mkdir()
    path.write_bytes(b"not a database" * 200)
    with pytest.raises(ImproperlyConfigured) as excinfo:
        resolve(git_repo)
    assert "not a readable registry" in str(excinfo.value)


def test_missing_git_is_improperly_configured(registry, git_repo, monkeypatch):
    monkeypatch.setattr("branchkeeper.git.repository.shutil.which", lambda name: None)
    with pytest.raises(ImproperlyConfigured) as excinfo:
        resolve(git_repo)
    assert "[git-not-found]" in str(excinfo.value)


# Never touches a database


def test_no_network_connection_is_opened(registry, git_repo, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("configure_databases() opened a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    add_owned_branch(registry, git_repo.path, "main", "bk_main_owned")
    assert resolved_name(git_repo) == "bk_main_owned"


def test_resolving_does_not_import_a_database_driver(registry, git_repo):
    code = (
        "import sys, branchkeeper; "
        f"branchkeeper.configure_databases({databases()!r}, config={{}}, debug=True, "
        f"base_dir={str(git_repo.path)!r}); "
        "print(sorted(m for m in sys.modules if m.startswith(('psycopg', 'django.db'))))"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert result.stdout.strip() == "[]"


def test_resolver_is_fast(registry, git_repo):
    durations = []
    for _ in range(20):
        start = time.perf_counter()
        resolve(git_repo)
        durations.append(time.perf_counter() - start)
    median_ms = statistics.median(durations) * 1000
    print(f"configure_databases() median: {median_ms:.1f} ms")
    if median_ms > 50:
        warnings.warn(f"configure_databases() median {median_ms:.1f} ms is over the 50 ms budget")
    assert median_ms < 150


# The sample project


def test_sample_project_on_a_feature_branch_uses_the_shared_database(sample_project_repo):
    path = registry_path(GitRepository(sample_project_repo.path).git_common_dir())
    with Registry.initialize(path) as registry:
        expected = shared_database_name("branchkeeper", registry.repository_key, "main")
    sample_project_repo.checkout("feature/tags", create=True)

    result = sample_project_repo.run_manage(
        "shell", "-c", "from django.conf import settings; print(settings.DATABASES['default']['NAME'])"
    )
    assert result.stdout.strip().splitlines()[-1] == expected


def test_sample_project_without_init_keeps_its_own_database(sample_project_repo):
    result = sample_project_repo.run_manage(
        "shell", "-c", "from django.conf import settings; print(settings.DATABASES['default']['NAME'])"
    )
    assert result.stdout.strip().splitlines()[-1] == "sample_project"


def test_owned_name_is_used_once_recorded(registry, git_repo):
    git_repo.checkout("feature/a", create=True)
    name = owned_database_name("branchkeeper", registry.repository_key, worktree_key(git_repo.path), "feature/a")
    add_owned_branch(registry, git_repo.path, "feature/a", name)
    assert resolved_name(git_repo) == name
