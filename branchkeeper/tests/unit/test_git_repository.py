import re
import subprocess

import pytest

from branchkeeper.exceptions import GitError, GitNotFound, NotAGitRepository
from branchkeeper.git.repository import GitRepository, normalize_remote_url
from branchkeeper.tests.helpers.git import run


def attempt(repo, *args):
    """Run a git command that is expected to stop part-way, such as a conflicting merge."""
    return subprocess.run(["git", *args], cwd=repo.path, capture_output=True, text=True)


def commit_file(repo, name, content, message):
    (repo.path / name).write_text(content)
    return repo.commit_all(message)


@pytest.fixture
def conflicting_repo(git_repo):
    """``main`` and ``feature/x`` both change ``file.txt`` from a common base."""
    commit_file(git_repo, "file.txt", "base\n", "base")
    git_repo.checkout("feature/x", create=True)
    commit_file(git_repo, "file.txt", "feature\n", "feature change")
    git_repo.checkout("main")
    commit_file(git_repo, "file.txt", "main\n", "main change")
    return git_repo


def test_normal_branch(git_repo):
    repo = GitRepository(git_repo.path)
    assert repo.repository_root() == git_repo.path.resolve()
    assert repo.git_common_dir() == git_repo.path.resolve() / ".git"
    assert repo.current_branch() == "main"
    assert re.fullmatch(r"[0-9a-f]{40}", repo.current_commit())
    assert repo.is_detached_head() is False
    assert repo.operation_in_progress() is None
    assert repo.has_unmerged_paths() is False
    assert repo.is_shallow() is False


def test_paths_are_absolute_from_a_subdirectory(git_repo):
    subdirectory = git_repo.path / "a" / "b"
    subdirectory.mkdir(parents=True)
    repo = GitRepository(subdirectory)
    assert repo.repository_root() == git_repo.path.resolve()
    assert repo.git_common_dir() == git_repo.path.resolve() / ".git"


def test_repository_without_commits(git_env, tmp_path):
    run(["git", "init", "--quiet", "--initial-branch=main"], cwd=tmp_path)
    repo = GitRepository(tmp_path)
    assert repo.current_branch() == "main"
    assert repo.current_commit() is None
    assert repo.is_detached_head() is False
    assert repo.local_branches() == []


def test_detached_head(git_repo):
    git_repo.git("switch", "--quiet", "--detach", "HEAD")
    repo = GitRepository(git_repo.path)
    assert repo.current_branch() is None
    assert repo.is_detached_head() is True
    assert repo.current_commit() == git_repo.git("rev-parse", "HEAD")


def test_not_a_repository(git_env, tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    with pytest.raises(NotAGitRepository):
        GitRepository(tmp_path).repository_root()


def test_missing_directory(tmp_path):
    with pytest.raises(NotAGitRepository):
        GitRepository(tmp_path / "missing").repository_root()


def test_missing_git_executable(git_repo, monkeypatch):
    monkeypatch.setattr("branchkeeper.git.repository.shutil.which", lambda name: None)
    with pytest.raises(GitNotFound) as excinfo:
        GitRepository(git_repo.path).current_branch()
    assert excinfo.value.hint


def test_other_git_failures_carry_stderr(git_repo):
    with pytest.raises(GitError) as excinfo:
        GitRepository(git_repo.path)._run("rev-parse", "--verify", "no-such-ref")
    assert "Needed a single revision" in str(excinfo.value)


def test_merge_with_conflict(conflicting_repo):
    assert attempt(conflicting_repo, "merge", "feature/x").returncode != 0
    repo = GitRepository(conflicting_repo.path)
    assert repo.operation_in_progress() == "merge"
    assert repo.is_merge_or_rebase_in_progress() is True
    assert repo.has_unmerged_paths() is True
    assert repo.current_branch() == "main"


def test_rebase_with_conflict(conflicting_repo):
    conflicting_repo.checkout("feature/x")
    assert attempt(conflicting_repo, "rebase", "main").returncode != 0
    repo = GitRepository(conflicting_repo.path)
    assert repo.operation_in_progress() == "rebase"
    assert repo.current_branch() is None
    assert repo.is_detached_head() is True
    assert repo.rebase_head_name() == "feature/x"


def test_apply_based_rebase_reads_head_name(conflicting_repo):
    conflicting_repo.checkout("feature/x")
    assert attempt(conflicting_repo, "rebase", "--apply", "main").returncode != 0
    repo = GitRepository(conflicting_repo.path)
    assert repo.operation_in_progress() == "rebase"
    assert repo.rebase_head_name() == "feature/x"


def test_am_with_conflict_is_not_reported_as_rebase(conflicting_repo, tmp_path):
    patch = tmp_path / "feature.patch"
    patch.write_text(conflicting_repo.git("format-patch", "-1", "feature/x", "--stdout") + "\n")
    assert attempt(conflicting_repo, "am", str(patch)).returncode != 0
    repo = GitRepository(conflicting_repo.path)
    assert repo.operation_in_progress() == "am"
    assert repo.rebase_head_name() is None


def test_no_rebase_head_name_outside_a_rebase(git_repo):
    assert GitRepository(git_repo.path).rebase_head_name() is None


def test_cherry_pick_with_conflict(conflicting_repo):
    assert attempt(conflicting_repo, "cherry-pick", "feature/x").returncode != 0
    assert GitRepository(conflicting_repo.path).operation_in_progress() == "cherry-pick"


def test_revert_with_conflict(conflicting_repo):
    commit_file(conflicting_repo, "file.txt", "main again\n", "second main change")
    assert attempt(conflicting_repo, "revert", "--no-edit", "HEAD~1").returncode != 0
    assert GitRepository(conflicting_repo.path).operation_in_progress() == "revert"


def test_bisect(git_repo):
    git_repo.git("bisect", "start")
    assert GitRepository(git_repo.path).operation_in_progress() == "bisect"


def test_linked_worktree(git_repo, tmp_path):
    worktree = git_repo.add_worktree(tmp_path / "wt", "feature/other")
    main_repo = GitRepository(git_repo.path)
    linked = GitRepository(worktree.path)
    assert linked.repository_root() == worktree.path.resolve()
    assert linked.repository_root() != main_repo.repository_root()
    assert linked.git_common_dir() == main_repo.git_common_dir()
    assert linked.current_branch() == "feature/other"


def test_operation_in_one_worktree_is_not_seen_in_another(conflicting_repo, tmp_path):
    worktree = conflicting_repo.add_worktree(tmp_path / "wt", "feature/x")
    assert attempt(worktree, "merge", "main").returncode != 0
    assert GitRepository(worktree.path).operation_in_progress() == "merge"
    assert GitRepository(conflicting_repo.path).operation_in_progress() is None


def test_shallow_clone(git_repo, tmp_path):
    commit_file(git_repo, "file.txt", "one\n", "one")
    commit_file(git_repo, "file.txt", "two\n", "two")
    clone = tmp_path / "clone"
    run(["git", "clone", "--quiet", "--depth", "1", f"file://{git_repo.path}", str(clone)], cwd=tmp_path)
    assert GitRepository(clone).is_shallow() is True
    assert GitRepository(clone).remote_identity() == str(git_repo.path)


def test_no_remote(git_repo):
    assert GitRepository(git_repo.path).remote_identity() is None


def test_remote_identity_drops_credentials(git_repo):
    git_repo.git("remote", "add", "origin", "https://alice:s3cret@GitHub.com/Org/Repo.git")
    identity = GitRepository(git_repo.path).remote_identity()
    assert identity == "github.com/Org/Repo"
    assert "s3cret" not in identity
    assert "alice" not in identity


@pytest.mark.parametrize(
    "url",
    [
        "git@github.com:Org/Repo.git",
        "github.com:Org/Repo",
        "https://github.com/Org/Repo.git",
        "https://github.com/Org/Repo/",
        "https://token@GitHub.com/Org/Repo",
        "https://user:password@github.com/Org/Repo.git",
        "ssh://git@github.com/Org/Repo.git",
        "ssh://git@github.com:22/Org/Repo.git",
        "  git@github.com:Org/Repo.git\n",
    ],
)
def test_remote_forms_normalize_to_one_identity(url):
    assert normalize_remote_url(url) == "github.com/Org/Repo"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("/srv/git/repo.git", "/srv/git/repo"),
        ("file:///srv/git/repo.git", "/srv/git/repo"),
        ("git@gitlab.example.com:group/sub/project.git", "gitlab.example.com/group/sub/project"),
    ],
)
def test_other_remote_forms(url, expected):
    assert normalize_remote_url(url) == expected


def test_local_branches_use_full_names(git_repo):
    git_repo.git("branch", "feature/a")
    git_repo.git("branch", "release")
    git_repo.git("tag", "release")  # makes %(refname:short) ambiguous
    assert sorted(GitRepository(git_repo.path).local_branches()) == ["feature/a", "main", "release"]


def test_is_ignored(git_repo):
    commit_file(git_repo, ".gitignore", "*.log\n", "ignore logs")
    repo = GitRepository(git_repo.path)
    assert repo.is_ignored("debug.log") is True
    assert repo.is_ignored("notes.txt") is False
    assert repo.is_ignored(git_repo.path / "nested" / "x.log") is True


def test_git_path_resolves_inside_the_worktree_git_dir(git_repo, tmp_path):
    worktree = git_repo.add_worktree(tmp_path / "wt", "feature/other")
    [merge_head] = GitRepository(worktree.path).git_path("MERGE_HEAD")
    assert merge_head.parent != git_repo.path.resolve() / ".git"
    assert merge_head.is_relative_to(git_repo.path.resolve() / ".git" / "worktrees")
