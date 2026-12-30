import pytest

from branchkeeper.database.naming import (
    MAX_NAME_BYTES,
    MAX_NAME_PREFIX_LENGTH,
    derived_name,
    owned_database_name,
    shared_database_name,
    slugify,
    validate_database_name,
)
from branchkeeper.exceptions import InvalidDatabaseName

REPO = "0123456789abcdef0123456789abcdef"
WORKTREE = "aaaaaaaaaaaaaaaa"
LONGEST_PREFIX = "b" * MAX_NAME_PREFIX_LENGTH

AWKWARD_BRANCHES = [
    "main",
    "feature/ABC-123_fix.v2",
    "release-1.2.3",
    "a/b/c/d",
    "  Spaced Name ",
    "bugfix/ümlaut-größe",
    "emoji/🚀-launch",
    "日本語",
    "///",
    "...",
    "_leading_and_trailing_",
    "x" * 300,
    "feature/" + "日本" * 100,
]


def test_names_are_pinned():
    # Names are stored in the registry and exist in PostgreSQL; changing the
    # algorithm would orphan every existing database.
    assert shared_database_name("branchkeeper", REPO, "main") == "branchkeeper_main_3a9b836a"
    assert (
        owned_database_name("branchkeeper", REPO, WORKTREE, "feature/ABC-123_fix.v2")
        == "branchkeeper_feature_abc_123_fix_v2_4ecdb251"
    )


def test_same_input_gives_same_name():
    assert owned_database_name("bk", REPO, WORKTREE, "feature/a") == owned_database_name(
        "bk", REPO, WORKTREE, "feature/a"
    )


@pytest.mark.parametrize("prefix", ["bk", "branchkeeper", LONGEST_PREFIX])
@pytest.mark.parametrize("branch", AWKWARD_BRANCHES)
def test_every_generated_name_is_valid_and_within_budget(prefix, branch):
    for name in (
        shared_database_name(prefix, REPO, branch),
        owned_database_name(prefix, REPO, WORKTREE, branch),
    ):
        assert validate_database_name(name) == name
        assert len(name.encode()) <= MAX_NAME_BYTES
        assert name.startswith(prefix + "_")
        assert "__" not in name.removeprefix(prefix)


def test_long_names_fill_the_budget_exactly():
    name = owned_database_name(LONGEST_PREFIX, REPO, WORKTREE, "feature/" + "x" * 80)
    assert len(name) == MAX_NAME_BYTES


def test_branches_sharing_a_long_prefix_get_different_names():
    common = "feature/" + "a" * 62
    first, second = common + "1" * 10, common + "2" * 10
    assert len(first) == len(second) == 80
    assert first[:70] == second[:70]
    for prefix in ("bk", LONGEST_PREFIX):
        assert owned_database_name(prefix, REPO, WORKTREE, first) != owned_database_name(
            prefix, REPO, WORKTREE, second
        )
        assert shared_database_name(prefix, REPO, first) != shared_database_name(
            prefix, REPO, second
        )


def test_branches_with_the_same_slug_get_different_names():
    # "feature/a", "feature-a" and "FEATURE.A" all slug to "feature_a".
    names = {
        owned_database_name("bk", REPO, WORKTREE, branch)
        for branch in ("feature/a", "feature-a", "FEATURE.A")
    }
    assert len(names) == 3


def test_shared_and_owned_names_for_main_differ():
    assert shared_database_name("bk", REPO, "main") != owned_database_name("bk", REPO, WORKTREE, "main")


def test_main_in_two_repositories_gets_two_names():
    other_repo = "fedcba9876543210fedcba9876543210"
    assert shared_database_name("bk", REPO, "main") != shared_database_name("bk", other_repo, "main")


def test_one_branch_in_two_worktrees_gets_two_names():
    assert owned_database_name("bk", REPO, "wt1", "feature/a") != owned_database_name(
        "bk", REPO, "wt2", "feature/a"
    )


@pytest.mark.parametrize(
    ("branch", "slug"),
    [
        ("main", "main"),
        ("Feature/ABC-123", "feature_abc_123"),
        ("bugfix/ümlaut", "bugfix_mlaut"),
        ("日本語", "branch"),
        ("///", "branch"),
        ("--a--b--", "a_b"),
    ],
)
def test_slugify(branch, slug):
    assert slugify(branch) == slug


@pytest.mark.parametrize("prefix", ["", "Bk", "1bk", "bk-dev", "b" * (MAX_NAME_PREFIX_LENGTH + 1)])
def test_invalid_prefix_is_a_programming_error(prefix):
    with pytest.raises(ValueError):
        shared_database_name(prefix, REPO, "main")


@pytest.mark.parametrize(
    "name",
    ["", "Main", "1db", "my-db", "my db", 'db"; DROP DATABASE x; --', "café", "a" * 59, None],
)
def test_validate_rejects(name):
    with pytest.raises(InvalidDatabaseName):
        validate_database_name(name)


@pytest.mark.parametrize("name", ["a", "_db", "branchkeeper_main_3a9b836a", "a" * 58])
def test_validate_accepts(name):
    assert validate_database_name(name) == name


def test_derived_name_appends_the_suffix_when_it_fits():
    assert derived_name("branchkeeper_main_3a9b836a", "_rs") == "branchkeeper_main_3a9b836a_rs"


def test_derived_name_of_a_full_length_name_stays_within_budget_and_unique():
    first = owned_database_name(LONGEST_PREFIX, REPO, WORKTREE, "feature/" + "x" * 80)
    second = owned_database_name(LONGEST_PREFIX, REPO, WORKTREE, "feature/" + "x" * 81)
    derived_first, derived_second = derived_name(first, "_rs"), derived_name(second, "_rs")
    assert len(derived_first) <= MAX_NAME_BYTES
    assert derived_first.endswith("_rs")
    assert derived_first != derived_second
    assert derived_name(first, "_old") != derived_first
    assert derived_name(first, "_rs") == derived_first


@pytest.mark.parametrize("suffix", ["", "rs", "_RS", "_r-s"])
def test_derived_name_rejects_bad_suffixes(suffix):
    with pytest.raises(ValueError):
        derived_name("branchkeeper_main_3a9b836a", suffix)
