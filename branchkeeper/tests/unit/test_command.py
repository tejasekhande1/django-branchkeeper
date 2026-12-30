"""The `branchkeeper` management command, run in the sample project."""

import re
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from branchkeeper.database.naming import shared_database_name

CONFIGURE_CALL = re.compile(r"DATABASES = branchkeeper\.configure_databases\(.*?\)\n", re.DOTALL)


def repository_key(output):
    return re.search(r"Repository key: +([0-9a-f]{32})", output).group(1)


def test_init_twice_keeps_the_repository_key(sample_project_repo):
    first = sample_project_repo.run_manage("branchkeeper", "init").stdout
    second = sample_project_repo.run_manage("branchkeeper", "init").stdout
    assert "Initialized BranchKeeper at" in first
    assert "already initialized" in second
    assert "No database was created or changed." in second
    assert repository_key(first) == repository_key(second)


def test_init_refuses_with_debug_off(sample_project_repo):
    result = sample_project_repo.run_manage("branchkeeper", "init", env={"DJANGO_DEBUG": "0"}, check=False)
    assert result.returncode == 1
    assert "[inactive]" in result.stderr
    assert not (sample_project_repo.path / ".git" / "branchkeeper").exists()


def test_status_shows_branch_and_database(sample_project_repo):
    key = repository_key(sample_project_repo.run_manage("branchkeeper", "init").stdout)
    sample_project_repo.checkout("feature/tags", create=True)
    output = sample_project_repo.run_manage("branchkeeper", "status").stdout
    expected = shared_database_name("branchkeeper", key, "main")
    assert re.search(r"Branch: +feature/tags at [0-9a-f]{12}", output)
    assert re.search(rf"Settings use \(default\): +{expected}\n", output)
    assert re.search(rf"Branch resolves to: +{expected} \(shared database", output)
    assert "Warning" not in output


def test_status_runs_before_init(sample_project_repo):
    output = sample_project_repo.run_manage("branchkeeper", "status").stdout
    assert "Settings use (default): sample_project" in output
    assert "not initialized" in output


def test_doctor_passes_after_init(sample_project_repo):
    sample_project_repo.run_manage("branchkeeper", "init")
    result = sample_project_repo.run_manage("branchkeeper", "doctor")
    assert "[fail]" not in result.stdout
    assert "Settings use database 'branchkeeper_main_" in result.stdout


def test_doctor_fails_before_init(sample_project_repo):
    result = sample_project_repo.run_manage("branchkeeper", "doctor", check=False)
    assert result.returncode == 1
    assert "[fail] No registry" in result.stdout
    assert "doctor found 1 problem(s)" in result.stderr


def test_doctor_fails_when_settings_do_not_call_the_resolver(sample_project_repo):
    sample_project_repo.run_manage("branchkeeper", "init")
    settings_file = sample_project_repo.path / "sample_project" / "settings.py"
    settings_file.write_text(CONFIGURE_CALL.sub("", settings_file.read_text(), count=1))

    result = sample_project_repo.run_manage("branchkeeper", "doctor", check=False)
    assert result.returncode == 1
    assert "[fail] settings.py does not call branchkeeper.configure_databases()" in result.stdout


def test_subcommand_is_required(sample_project_repo):
    result = sample_project_repo.run_manage("branchkeeper", check=False)
    assert result.returncode != 0
    assert "subcommand" in result.stderr


def test_call_command_in_process(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo.path)
    out = StringIO()
    with override_settings(DEBUG=True, BRANCHKEEPER={}):
        call_command("branchkeeper", "init", stdout=out)
        call_command("branchkeeper", "status", stdout=out)
    assert "Initialized BranchKeeper" in out.getvalue()
    assert "Branch:" in out.getvalue()


def test_call_command_turns_errors_into_command_errors(git_repo, monkeypatch):
    monkeypatch.chdir(git_repo.path)
    with override_settings(DEBUG=False, BRANCHKEEPER={}):
        with pytest.raises(CommandError) as excinfo:
            call_command("branchkeeper", "init", stdout=StringIO())
    assert "[inactive]" in str(excinfo.value)
