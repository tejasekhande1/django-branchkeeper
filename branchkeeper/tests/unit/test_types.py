import dataclasses
from pathlib import Path

import pytest

from branchkeeper.types import (
    BranchIdentity,
    DatabaseStatus,
    OperationStatus,
    SnapshotPurpose,
)


def test_stored_enum_values_are_pinned():
    # These strings are written to the registry; a rename breaks existing rows.
    assert [s.value for s in DatabaseStatus] == [
        "PENDING", "LIVE", "HIBERNATED", "FAILED", "DELETED",
    ]
    assert SnapshotPurpose("pre_breaking") is SnapshotPurpose.PRE_BREAKING
    assert len(OperationStatus) == 17


def test_enum_members_compare_equal_to_stored_strings():
    assert DatabaseStatus.LIVE == "LIVE"


def test_identity_is_immutable():
    identity = BranchIdentity(
        repository_key="r",
        worktree_key="w",
        worktree_path=Path("/tmp/w"),
        branch_name="main",
        commit=None,
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        identity.branch_name = "other"
