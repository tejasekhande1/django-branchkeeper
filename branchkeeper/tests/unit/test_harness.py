from branchkeeper.tests.helpers.git import AUTHOR_EMAIL

ADD_TAGS = 'migrations.AddField("note", "tags", models.CharField(max_length=100, null=True))'


def test_git_repo_is_hermetic(git_repo):
    assert git_repo.current_branch() == "main"
    assert git_repo.git("log", "--format=%ae", "-1") == AUTHOR_EMAIL


def test_branch_with_migration_is_committed(sample_project_repo):
    repo = sample_project_repo
    repo.checkout("feature/tags", create=True)
    path = repo.add_migration("notes", "0002_note_tags", ADD_TAGS)
    repo.commit_all("add tags migration")

    assert repo.current_branch() == "feature/tags"
    changed = repo.git("show", "--name-only", "--format=", "HEAD").splitlines()
    assert changed == ["notes/migrations/0002_note_tags.py"]

    repo.checkout("main")
    assert not path.exists()


def test_added_migration_loads_into_graph(sample_project_repo):
    sample_project_repo.add_migration("notes", "0002_note_tags", ADD_TAGS)
    result = sample_project_repo.run_manage(
        "shell",
        "-c",
        "from django.db.migrations.loader import MigrationLoader; "
        "print(MigrationLoader(None).graph.leaf_nodes('notes'))",
    )
    assert result.stdout.strip().splitlines()[-1] == "[('notes', '0002_note_tags')]"


def test_sample_project_passes_system_checks(sample_project_repo):
    result = sample_project_repo.run_manage("check")
    assert "no issues" in result.stdout


def test_worktree_shares_common_dir(sample_project_repo, tmp_path):
    worktree = sample_project_repo.add_worktree(tmp_path / "wt", "feature/other")
    assert worktree.current_branch() == "feature/other"
    common = sample_project_repo.git("rev-parse", "--path-format=absolute", "--git-common-dir")
    assert worktree.git("rev-parse", "--path-format=absolute", "--git-common-dir") == common
