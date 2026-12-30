import pytest

from branchkeeper.conf import load_config
from branchkeeper.exceptions import DetachedHead, GitStateError
from branchkeeper.git.detector import detect, require_clean_state, worktree_key
from branchkeeper.git.repository import GitRepository
from branchkeeper.tests.helpers.git import run

REPOSITORY_KEY = "0123456789abcdef0123456789abcdef"


def config(**groups):
    return load_config(groups)


def test_identity_of_a_normal_branch(git_repo):
    identity = detect(GitRepository(git_repo.path), config(), REPOSITORY_KEY)
    assert identity.repository_key == REPOSITORY_KEY
    assert identity.worktree_path == git_repo.path.resolve()
    assert identity.worktree_key == worktree_key(git_repo.path)
    assert len(identity.worktree_key) == 16
    assert identity.branch_name == "main"
    assert identity.commit == git_repo.git("rev-parse", "HEAD")


def test_identity_is_stable_across_calls(git_repo):
    repo = GitRepository(git_repo.path)
    assert detect(repo, config(), REPOSITORY_KEY) == detect(repo, config(), REPOSITORY_KEY)


def test_symlinked_path_gives_the_same_worktree_key(git_repo, tmp_path):
    link = tmp_path / "link"
    link.symlink_to(git_repo.path, target_is_directory=True)
    via_link = detect(GitRepository(link), config(), REPOSITORY_KEY)
    direct = detect(GitRepository(git_repo.path), config(), REPOSITORY_KEY)
    assert via_link.worktree_key == direct.worktree_key
    assert worktree_key(link) == worktree_key(git_repo.path)


def test_subdirectory_gives_the_worktree_identity(git_repo):
    subdirectory = git_repo.path / "app"
    subdirectory.mkdir()
    from_subdirectory = detect(GitRepository(subdirectory), config(), REPOSITORY_KEY)
    assert from_subdirectory == detect(GitRepository(git_repo.path), config(), REPOSITORY_KEY)


def test_two_worktrees_share_the_registry_location_but_not_the_worktree_key(git_repo, tmp_path):
    worktree = git_repo.add_worktree(tmp_path / "wt", "feature/a")
    main_repo, linked_repo = GitRepository(git_repo.path), GitRepository(worktree.path)
    main = detect(main_repo, config(), REPOSITORY_KEY)
    linked = detect(linked_repo, config(), REPOSITORY_KEY)

    # One registry lives in the common Git directory, so both read the same key.
    assert main_repo.git_common_dir() == linked_repo.git_common_dir()
    assert main.worktree_key != linked.worktree_key
    assert (main.branch_name, linked.branch_name) == ("main", "feature/a")


def test_branch_without_commits(git_env, tmp_path):
    run(["git", "init", "--quiet", "--initial-branch=main"], cwd=tmp_path)
    identity = detect(GitRepository(tmp_path), config(), REPOSITORY_KEY)
    assert identity.branch_name == "main"
    assert identity.commit is None


def test_detached_head_is_refused_by_default(git_repo):
    git_repo.git("switch", "--quiet", "--detach", "HEAD")
    with pytest.raises(DetachedHead) as excinfo:
        detect(GitRepository(git_repo.path), config(), REPOSITORY_KEY)
    assert git_repo.git("rev-parse", "HEAD")[:12] in str(excinfo.value)
    assert "ALLOW_DETACHED_HEAD" in excinfo.value.hint


def test_detached_head_gets_a_commit_identity_when_allowed(git_repo):
    git_repo.git("switch", "--quiet", "--detach", "HEAD")
    identity = detect(
        GitRepository(git_repo.path), config(GIT={"ALLOW_DETACHED_HEAD": True}), REPOSITORY_KEY
    )
    assert identity.branch_name == "detached/" + git_repo.git("rev-parse", "HEAD")[:12]
    assert identity.branch_name != "HEAD"


def test_rebase_keeps_the_rebased_branch_identity(conflicting_repo):
    conflicting_repo.checkout("feature/x")
    assert conflicting_repo.attempt("rebase", "main").returncode != 0
    identity = detect(GitRepository(conflicting_repo.path), config(), REPOSITORY_KEY)
    assert identity.branch_name == "feature/x"


def start_merge(repo):
    assert repo.attempt("merge", "feature/x").returncode != 0


def start_rebase(repo):
    repo.checkout("feature/x")
    assert repo.attempt("rebase", "main").returncode != 0


def start_cherry_pick(repo):
    assert repo.attempt("cherry-pick", "feature/x").returncode != 0


def start_revert(repo):
    repo.commit_file("file.txt", "main again\n", "second main change")
    assert repo.attempt("revert", "--no-edit", "HEAD~1").returncode != 0


def start_bisect(repo):
    repo.git("bisect", "start")


def start_am(repo):
    patch = repo.path.parent / "feature.patch"
    patch.write_text(repo.git("format-patch", "-1", "feature/x", "--stdout") + "\n")
    assert repo.attempt("am", str(patch)).returncode != 0


@pytest.mark.parametrize(
    ("start", "operation", "finish"),
    [
        (start_merge, "merge", "git merge --abort"),
        (start_rebase, "rebase", "git rebase --continue"),
        (start_cherry_pick, "cherry-pick", "git cherry-pick --abort"),
        (start_revert, "revert", "git revert --abort"),
        (start_bisect, "bisect", "git bisect reset"),
        (start_am, "am", "git am --abort"),
    ],
    ids=lambda value: value if isinstance(value, str) else None,
)
def test_operation_in_progress_is_refused_with_its_name(conflicting_repo, start, operation, finish):
    start(conflicting_repo)
    with pytest.raises(GitStateError) as excinfo:
        require_clean_state(GitRepository(conflicting_repo.path), config())
    assert f"A {operation} is in progress" in excinfo.value.message
    assert finish in excinfo.value.hint
    assert "branchkeeper sync" in excinfo.value.hint
    assert excinfo.value.code == "git-operation-in-progress"


def test_unmerged_paths_without_an_operation_are_refused(git_repo):
    git_repo.commit_file("file.txt", "base\n", "base")
    (git_repo.path / "file.txt").write_text("stashed\n")
    git_repo.git("stash")
    git_repo.commit_file("file.txt", "committed\n", "conflicting change")
    assert git_repo.attempt("stash", "pop").returncode != 0

    repo = GitRepository(git_repo.path)
    assert repo.operation_in_progress() is None
    with pytest.raises(GitStateError) as excinfo:
        require_clean_state(repo, config())
    assert excinfo.value.code == "unmerged-paths"


def test_clean_repository_passes(git_repo):
    require_clean_state(GitRepository(git_repo.path), config(SAFETY={"REQUIRE_CLEAN_GIT_STATE": True}))


def test_uncommitted_changes_pass_by_default(git_repo):
    (git_repo.path / "draft.txt").write_text("work in progress\n")
    require_clean_state(GitRepository(git_repo.path), config())


@pytest.mark.parametrize("staged", [True, False])
def test_uncommitted_changes_refused_when_clean_state_required(git_repo, staged):
    git_repo.commit_file("file.txt", "base\n", "base")
    (git_repo.path / "file.txt").write_text("changed\n")
    if staged:
        git_repo.git("add", "file.txt")
    with pytest.raises(GitStateError) as excinfo:
        require_clean_state(
            GitRepository(git_repo.path), config(SAFETY={"REQUIRE_CLEAN_GIT_STATE": True})
        )
    assert excinfo.value.code == "uncommitted-changes"


def test_untracked_migration_counts_as_uncommitted(sample_project_repo):
    sample_project_repo.add_migration(
        "notes", "0002_note_tags",
        'migrations.AddField("note", "tags", models.CharField(max_length=100, null=True))',
    )
    with pytest.raises(GitStateError):
        require_clean_state(
            GitRepository(sample_project_repo.path), config(SAFETY={"REQUIRE_CLEAN_GIT_STATE": True})
        )
