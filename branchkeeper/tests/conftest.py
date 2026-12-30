import pytest

from branchkeeper.tests.helpers.git import HERMETIC_ENV, UNSET_ENV, GitRepo
from branchkeeper.tests.helpers.project import SampleProject


@pytest.fixture
def git_env(monkeypatch):
    """Make every Git call in the test, including subprocesses, ignore outside config."""
    for name in UNSET_ENV:
        monkeypatch.delenv(name, raising=False)
    for name, value in HERMETIC_ENV.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def git_repo(git_env, tmp_path):
    """A repository on ``main`` with one empty commit."""
    return GitRepo.init(tmp_path / "repo")


@pytest.fixture
def sample_project_repo(git_repo):
    """The sample Django project committed on ``main`` of a fresh repository."""
    return SampleProject.copy_into(git_repo)
