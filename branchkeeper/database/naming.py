import hashlib
import re

from branchkeeper.exceptions import InvalidDatabaseName

# PostgreSQL silently truncates identifiers past 63 bytes, and Django names
# the test database "test_" + NAME, so generated names stop at 58.
MAX_NAME_BYTES = 58
HASH_LENGTH = 8
MIN_SLUG_LENGTH = 11
# prefix + "_" + slug + "_" + hash
MAX_NAME_PREFIX_LENGTH = MAX_NAME_BYTES - HASH_LENGTH - 2 - MIN_SLUG_LENGTH

VALID_NAME = re.compile(r"[a-z_][a-z0-9_]*")
VALID_PREFIX = re.compile(r"[a-z][a-z0-9_]*")
VALID_SUFFIX = re.compile(r"_[a-z0-9_]+")
NOT_SLUG_CHARACTERS = re.compile(r"[^a-z0-9]+")
EMPTY_SLUG = "branch"


def shared_database_name(prefix, repository_key, base_branch):
    """Name of the shared database a base branch owns."""
    return _generate(prefix, base_branch, ("shared", repository_key, base_branch))


def owned_database_name(prefix, repository_key, worktree_key, branch):
    """Name of the database a branch owns in one worktree after forking."""
    return _generate(prefix, branch, ("owned", repository_key, worktree_key, branch))


def derived_name(name, suffix):
    """Name for a temporary database next to ``name``, such as a restore target.

    ``name + suffix`` when it fits; otherwise ``name`` is shortened and a hash
    of the full name keeps the result unique.
    """
    validate_database_name(name)
    if not VALID_SUFFIX.fullmatch(suffix):
        raise ValueError(f"Suffix must match {VALID_SUFFIX.pattern}, got {suffix!r}.")
    if len(name) + len(suffix) <= MAX_NAME_BYTES:
        return name + suffix
    room = MAX_NAME_BYTES - len(suffix) - HASH_LENGTH - 1
    shortened = name[:room].rstrip("_")
    return validate_database_name(f"{shortened}_{_hash((name,))}{suffix}")


def validate_database_name(name):
    """Return ``name`` if BranchKeeper may use it as a database name, else raise."""
    if not isinstance(name, str) or not VALID_NAME.fullmatch(name):
        raise InvalidDatabaseName(
            f"{name!r} is not a valid database name: only lowercase letters, "
            "digits and underscores, not starting with a digit."
        )
    if len(name.encode()) > MAX_NAME_BYTES:
        raise InvalidDatabaseName(
            f"{name!r} is {len(name.encode())} bytes; database names are limited "
            f"to {MAX_NAME_BYTES}."
        )
    return name


def slugify(branch):
    """ASCII slug of a branch name: lowercase letters and digits joined by "_"."""
    slug = NOT_SLUG_CHARACTERS.sub("_", branch.lower()).strip("_")
    return slug or EMPTY_SLUG


def _generate(prefix, branch, identity):
    if not VALID_PREFIX.fullmatch(prefix) or len(prefix) > MAX_NAME_PREFIX_LENGTH:
        raise ValueError(f"Invalid database name prefix {prefix!r}.")
    room = MAX_NAME_BYTES - len(prefix) - HASH_LENGTH - 2
    slug = slugify(branch)[:room].rstrip("_") or EMPTY_SLUG
    return validate_database_name(f"{prefix}_{slug}_{_hash(identity)}")


def _hash(parts):
    # The hash covers the full identity, never the truncated slug.
    joined = "\0".join(parts).encode("utf-8", "surrogateescape")
    return hashlib.sha256(joined).hexdigest()[:HASH_LENGTH]
