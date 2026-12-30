import pytest

from branchkeeper import exceptions
from branchkeeper.exceptions import BranchKeeperError, DetachedHead, GitError


def all_subclasses(cls):
    for subclass in cls.__subclasses__():
        yield subclass
        yield from all_subclasses(subclass)


ERRORS = sorted(all_subclasses(BranchKeeperError), key=lambda cls: cls.__name__)


@pytest.mark.parametrize("error_class", ERRORS, ids=lambda cls: cls.__name__)
def test_every_error_has_code_and_hint(error_class):
    error = error_class("something went wrong")
    assert error.code and error.code != BranchKeeperError.code
    assert error.hint
    assert str(error) == f"[{error.code}] something went wrong\nHint: {error.hint}"


def test_codes_are_unique():
    codes = [cls.code for cls in ERRORS]
    assert len(codes) == len(set(codes))


def test_every_error_is_exported_from_module():
    assert {cls.__name__ for cls in ERRORS} <= set(vars(exceptions))


def test_code_and_hint_can_be_overridden():
    error = DetachedHead("HEAD is detached", code="custom-code", hint="Do this instead.")
    assert str(error) == "[custom-code] HEAD is detached\nHint: Do this instead."
    assert DetachedHead.code == "detached-head"


def test_git_errors_share_a_base():
    assert issubclass(DetachedHead, GitError)
    with pytest.raises(GitError):
        raise DetachedHead("HEAD is detached")


def test_message_attribute_is_the_plain_message():
    assert DetachedHead("HEAD is detached").message == "HEAD is detached"
