import dataclasses

import pytest

from branchkeeper.database.connections import resolve
from branchkeeper.database.naming import shared_database_name
from branchkeeper.services.initialize import initialize
from branchkeeper.services.status import collect_status


def databases(name="myproject"):
    return {"default": {"ENGINE": "django.db.backends.postgresql", "NAME": name}}


def status(repo, *, config=None, debug=True, settings_name="myproject", resolved=True):
    """Status as a process sees it whose settings resolved (or not) at startup."""
    config = config or {}
    process_resolution = resolve(config, debug=debug, base_dir=repo.path) if resolved else None
    if process_resolution is not None and settings_name is None:
        settings_name = process_resolution.database_name
    return collect_status(
        config,
        debug=debug,
        base_dir=repo.path,
        databases=databases(settings_name),
        process_resolution=process_resolution,
    )


@pytest.fixture
def initialized(git_repo):
    result = initialize({}, debug=True, base_dir=git_repo.path)
    git_repo.repository_key = result.repository_key
    return git_repo


def test_not_initialized(git_repo):
    result = status(git_repo)
    assert result.repository_key is None
    assert result.current_database is None
    assert result.branch == "main"
    assert result.commit == git_repo.git("rev-parse", "HEAD")
    assert any("not initialized" in warning for warning in result.warnings)


def test_initialized_feature_branch_uses_the_shared_database(initialized):
    initialized.checkout("feature/a", create=True)
    result = status(initialized, settings_name=None)
    expected = shared_database_name("branchkeeper", initialized.repository_key, "main")
    assert result.repository_key == initialized.repository_key
    assert result.branch == "feature/a"
    assert result.current_database == expected
    assert result.settings_database == expected
    assert result.current_from_record is False
    assert result.warnings == []


def test_settings_that_do_not_call_the_resolver_are_reported(initialized):
    result = status(initialized, resolved=False)
    assert result.settings_database == "myproject"
    assert any("does not call branchkeeper.configure_databases()" in w for w in result.warnings)


def test_stale_process_after_a_branch_switch_is_reported(initialized):
    process_resolution = resolve({}, debug=True, base_dir=initialized.path)
    stale = dataclasses.replace(process_resolution, database_name="bk_old_branch")
    result = collect_status(
        {},
        debug=True,
        base_dir=initialized.path,
        databases=databases("bk_old_branch"),
        process_resolution=stale,
    )
    assert any("Restart long-running processes" in w for w in result.warnings)


def test_inactive_with_debug_off(initialized):
    result = status(initialized, debug=False)
    assert result.inactive_reason == "DEBUG is off"
    assert result.current_database is None
    assert any("inactive" in warning for warning in result.warnings)


def test_detached_head_reports_why_no_database_resolves(initialized):
    initialized.git("switch", "--quiet", "--detach", "HEAD")
    result = status(initialized, resolved=False)
    assert result.branch is None
    assert result.current_database is None
    assert any("HEAD is detached" in warning for warning in result.warnings)


def test_operation_in_progress_is_reported(conflicting_repo):
    initialize({}, debug=True, base_dir=conflicting_repo.path)
    assert conflicting_repo.attempt("merge", "feature/x").returncode != 0
    result = status(conflicting_repo, settings_name=None)
    assert result.operation == "merge"
    assert any("merge is in progress" in warning for warning in result.warnings)
