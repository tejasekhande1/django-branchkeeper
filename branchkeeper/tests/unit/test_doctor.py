import dataclasses

import pytest

from branchkeeper.database.connections import resolve
from branchkeeper.git.repository import GitRepository
from branchkeeper.services.doctor import Outcome, run_checks
from branchkeeper.services.initialize import initialize
from branchkeeper.services.registry import registry_path
from branchkeeper.tests.helpers.git import run


def doctor(repo, *, config=None, debug=True, resolved=True, base_dir=None):
    config = config or {}
    base_dir = base_dir or repo.path
    process_resolution = resolve(config, debug=debug, base_dir=base_dir) if resolved else None
    return run_checks(config, debug=debug, base_dir=base_dir, process_resolution=process_resolution)


def outcomes(checks, outcome):
    return [check.message for check in checks if check.outcome is outcome]


def has(checks, outcome, text):
    return any(text in message for message in outcomes(checks, outcome))


@pytest.fixture
def initialized(git_repo):
    initialize({}, debug=True, base_dir=git_repo.path)
    return git_repo


def test_healthy_repository_has_no_warnings_or_failures(initialized):
    checks = doctor(initialized)
    assert outcomes(checks, Outcome.FAIL) == []
    assert outcomes(checks, Outcome.WARN) == []
    assert has(checks, Outcome.OK, "Git ")
    assert has(checks, Outcome.OK, "Settings use database")


def test_missing_registry_fails_with_init_hint(git_repo):
    checks = doctor(git_repo)
    [failure] = [check for check in checks if check.outcome is Outcome.FAIL]
    assert "No registry" in failure.message
    assert "branchkeeper init" in failure.hint


def test_settings_that_do_not_call_the_resolver_fail(initialized):
    checks = doctor(initialized, resolved=False)
    [failure] = [check for check in checks if check.outcome is Outcome.FAIL]
    assert "does not call branchkeeper.configure_databases()" in failure.message
    assert "configure_databases(DATABASES" in failure.hint


def test_resolution_that_no_longer_matches_warns(initialized, monkeypatch):
    process_resolution = resolve({}, debug=True, base_dir=initialized.path)
    stale = dataclasses.replace(process_resolution, database_name="bk_other")
    checks = run_checks({}, debug=True, base_dir=initialized.path, process_resolution=stale)
    assert has(checks, Outcome.WARN, "now resolves to")


def test_group_readable_registry_fails(initialized):
    path = registry_path(GitRepository(initialized.path).git_common_dir())
    path.chmod(0o644)
    checks = doctor(initialized)
    assert has(checks, Outcome.FAIL, "Readable by other users")


def test_some_missing_shared_branches_warn(initialized):
    checks = doctor(initialized, config={"DATABASE": {"SHARED_BRANCHES": ["main", "develop"]}})
    assert has(checks, Outcome.WARN, "not found as local branches: develop")
    assert outcomes(checks, Outcome.FAIL) == []


def test_no_existing_shared_branch_fails(initialized):
    checks = doctor(initialized, config={"DATABASE": {"SHARED_BRANCHES": ["develop"]}})
    assert has(checks, Outcome.FAIL, "not found as local branches: develop")


def test_inactive_warns_and_skips_the_settings_check(initialized):
    checks = doctor(initialized, debug=False)
    assert has(checks, Outcome.WARN, "inactive: DEBUG is off")
    assert not any("Settings use" in message for message in outcomes(checks, Outcome.OK))
    assert outcomes(checks, Outcome.FAIL) == []


def test_override_warns(initialized):
    checks = doctor(initialized, config={"ALLOW_WITHOUT_DEBUG": True}, debug=False)
    assert has(checks, Outcome.WARN, "ALLOW_WITHOUT_DEBUG")


def test_invalid_config_fails(initialized):
    checks = doctor(initialized, config={"ENABLD": True}, resolved=False)
    assert has(checks, Outcome.FAIL, "BRANCHKEEPER setting is invalid")


def test_detached_head_warns_and_fails_to_resolve(initialized):
    initialized.git("switch", "--quiet", "--detach", "HEAD")
    checks = doctor(initialized, resolved=False)
    assert has(checks, Outcome.WARN, "HEAD is detached")
    assert has(checks, Outcome.FAIL, "No database can be resolved")


def test_operation_in_progress_warns(conflicting_repo):
    initialize({}, debug=True, base_dir=conflicting_repo.path)
    assert conflicting_repo.attempt("merge", "feature/x").returncode != 0
    assert has(doctor(conflicting_repo), Outcome.WARN, "merge is in progress")


def test_shallow_clone_warns(git_repo, tmp_path):
    git_repo.commit_file("file.txt", "one\n", "one")
    clone = tmp_path / "clone"
    run(["git", "clone", "--quiet", "--depth", "1", f"file://{git_repo.path}", str(clone)], cwd=tmp_path)
    checks = run_checks({}, debug=True, base_dir=clone, process_resolution=None)
    assert has(checks, Outcome.WARN, "shallow clone")


def test_outside_a_repository_fails(git_env, tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    checks = run_checks({}, debug=True, base_dir=tmp_path, process_resolution=None)
    assert has(checks, Outcome.FAIL, "not inside a Git repository")


def test_old_git_fails(initialized, monkeypatch):
    monkeypatch.setattr("branchkeeper.services.doctor.git_version", lambda: (2, 30, 9))
    [check] = doctor(initialized, resolved=False)
    assert check.outcome is Outcome.FAIL
    assert "older than 2.31" in check.message


def test_missing_git_fails(initialized, monkeypatch):
    monkeypatch.setattr("branchkeeper.git.repository.shutil.which", lambda name: None)
    [check] = run_checks({}, debug=True, base_dir=initialized.path, process_resolution=None)
    assert check.outcome is Outcome.FAIL
    assert "git executable was not found" in check.message
