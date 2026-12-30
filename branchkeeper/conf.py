import difflib
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from branchkeeper.database.naming import MAX_NAME_PREFIX_LENGTH, VALID_PREFIX
from branchkeeper.exceptions import BranchKeeperInactive, ConfigurationError

logger = logging.getLogger("branchkeeper")


@dataclass(frozen=True, slots=True)
class DatabaseConfig:
    alias: str
    name_prefix: str
    create_if_missing: bool
    drop_on_clean: bool
    shared_branches: tuple[str, ...]
    isolate_all: bool
    clone_fallback: str
    maintenance_db: str
    pg_dump: Path | None
    pg_restore: Path | None


@dataclass(frozen=True, slots=True)
class StorageConfig:
    auto_gc: bool
    max_live_databases: int
    hibernate_after_days: int
    delete_hibernated_after_days: int


@dataclass(frozen=True, slots=True)
class GitConfig:
    auto_detect: bool
    install_hooks: bool
    allow_detached_head: bool
    migration_globs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SnapshotConfig:
    enabled: bool
    directory: Path | None  # None means <git-common-dir>/branchkeeper/snapshots
    tables: tuple[str, ...] | None  # None means a full database snapshot
    exclude_tables: tuple[str, ...]
    retention: int
    compress: bool


@dataclass(frozen=True, slots=True)
class SafetyConfig:
    require_clean_git_state: bool
    backup_before_restore: bool
    fail_on_inconsistent_migrations: bool
    allow_database_drop: bool
    lock_timeout_seconds: float


@dataclass(frozen=True, slots=True)
class Config:
    enabled: bool
    allow_without_debug: bool
    database: DatabaseConfig
    storage: StorageConfig
    git: GitConfig
    snapshot: SnapshotConfig
    safety: SafetyConfig


class _Invalid(Exception):
    pass


def _boolean(value):
    if not isinstance(value, bool):
        raise _Invalid(f"must be True or False, got {value!r}")
    return value


def _positive_int(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Invalid(f"must be an integer, got {value!r}")
    if value < 1:
        raise _Invalid(f"must be at least 1, got {value}")
    return value


def _positive_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Invalid(f"must be a number, got {value!r}")
    if value <= 0:
        raise _Invalid(f"must be greater than 0, got {value}")
    return value


def _string(value):
    if not isinstance(value, str) or not value:
        raise _Invalid(f"must be a non-empty string, got {value!r}")
    return value


def _choice(*options):
    def validate(value):
        if value not in options:
            allowed = " or ".join(repr(option) for option in options)
            raise _Invalid(f"must be {allowed}, got {value!r}")
        return value

    return validate


def _string_list(*, allow_empty, unique=False):
    def validate(value):
        if not isinstance(value, (list, tuple)):
            raise _Invalid(f"must be a list of strings, got {value!r}")
        if not value and not allow_empty:
            raise _Invalid("must not be empty")
        for item in value:
            if not isinstance(item, str) or not item:
                raise _Invalid(f"must contain only non-empty strings, got {item!r}")
        if unique and len(set(value)) != len(value):
            raise _Invalid(f"must not contain duplicates, got {list(value)!r}")
        return tuple(value)

    return validate


def _path(value):
    if isinstance(value, str) and value:
        return Path(value)
    if isinstance(value, os.PathLike):
        return Path(value)
    raise _Invalid(f"must be a non-empty path, got {value!r}")


def _optional(validate):
    def validate_optional(value):
        return None if value is None else validate(value)

    return validate_optional


def _name_prefix(value):
    _string(value)
    if not VALID_PREFIX.fullmatch(value):
        raise _Invalid(
            "must start with a lowercase letter and contain only lowercase "
            f"letters, digits and underscores, got {value!r}"
        )
    if len(value) > MAX_NAME_PREFIX_LENGTH:
        raise _Invalid(
            f"must be at most {MAX_NAME_PREFIX_LENGTH} characters to leave room "
            f"for the branch name in a database name, got {len(value)}"
        )
    return value


def _tables(value):
    if value is not None and isinstance(value, (list, tuple)) and not value:
        raise _Invalid("must be None for a full snapshot, or a non-empty list of tables")
    return _optional(_string_list(allow_empty=False))(value)


# Each leaf is (default, validator); each nested dict is a settings group.
SCHEMA = {
    "ENABLED": (True, _boolean),
    "ALLOW_WITHOUT_DEBUG": (False, _boolean),
    "DATABASE": {
        "ALIAS": ("default", _string),
        "NAME_PREFIX": ("branchkeeper", _name_prefix),
        "CREATE_IF_MISSING": (True, _boolean),
        "DROP_ON_CLEAN": (False, _boolean),
        "SHARED_BRANCHES": (["main"], _string_list(allow_empty=False, unique=True)),
        "ISOLATE_ALL": (False, _boolean),
        "CLONE_FALLBACK": ("dump", _choice("dump", "fail")),
        "MAINTENANCE_DB": ("postgres", _string),
        "PG_DUMP": (None, _optional(_path)),  # None means look up on PATH
        "PG_RESTORE": (None, _optional(_path)),
    },
    "STORAGE": {
        "AUTO_GC": (True, _boolean),
        "MAX_LIVE_DATABASES": (5, _positive_int),
        "HIBERNATE_AFTER_DAYS": (14, _positive_int),
        "DELETE_HIBERNATED_AFTER_DAYS": (90, _positive_int),
    },
    "GIT": {
        "AUTO_DETECT": (True, _boolean),
        "INSTALL_HOOKS": (False, _boolean),
        "ALLOW_DETACHED_HEAD": (False, _boolean),
        "MIGRATION_GLOBS": (["**/migrations/*.py"], _string_list(allow_empty=False)),
    },
    "SNAPSHOT": {
        "ENABLED": (True, _boolean),
        "DIRECTORY": (None, _optional(_path)),
        "TABLES": (None, _tables),
        "EXCLUDE_TABLES": ([], _string_list(allow_empty=True)),
        "RETENTION": (10, _positive_int),
        "COMPRESS": (True, _boolean),
    },
    "SAFETY": {
        "REQUIRE_CLEAN_GIT_STATE": (False, _boolean),
        "BACKUP_BEFORE_RESTORE": (True, _boolean),
        "FAIL_ON_INCONSISTENT_MIGRATIONS": (True, _boolean),
        "ALLOW_DATABASE_DROP": (False, _boolean),
        "LOCK_TIMEOUT_SECONDS": (60, _positive_number),
    },
}

GROUPS = {
    "DATABASE": DatabaseConfig,
    "STORAGE": StorageConfig,
    "GIT": GitConfig,
    "SNAPSHOT": SnapshotConfig,
    "SAFETY": SafetyConfig,
}


def load_config(raw=None):
    """Validate the ``BRANCHKEEPER`` settings dict and return a ``Config``.

    Every problem is collected and reported in one ``ConfigurationError``.
    """
    problems = []
    values = _validate(raw if raw is not None else {}, SCHEMA, "BRANCHKEEPER", problems)
    if problems:
        listing = "\n".join(f"  - {problem}" for problem in problems)
        raise ConfigurationError(f"The BRANCHKEEPER setting is invalid:\n{listing}")
    groups = {
        key.lower(): GROUPS[key](**values.pop(key.lower()))
        for key in GROUPS
    }
    return Config(**values, **groups)


def _validate(raw, schema, path, problems):
    if not isinstance(raw, dict):
        problems.append(f"{path} must be a dict, got {raw!r}")
        return None
    for key in raw:
        if key not in schema:
            problems.append(_unknown_key(path, key, schema))
    values = {}
    for key, spec in schema.items():
        key_path = f"{path}[{key!r}]"
        if isinstance(spec, dict):
            values[key.lower()] = _validate(raw.get(key, {}), spec, key_path, problems)
            continue
        default, validate = spec
        try:
            values[key.lower()] = validate(raw.get(key, default))
        except _Invalid as error:
            problems.append(f"{key_path} {error}")
    return values


def _unknown_key(path, key, schema):
    message = f"{path} has unknown key {key!r}"
    if isinstance(key, str):
        matches = difflib.get_close_matches(key.upper(), list(schema), n=1)
        if matches:
            message += f"; did you mean {matches[0]!r}?"
    return message


def is_active(config, debug):
    """Whether BranchKeeper may run: enabled, and DEBUG on or explicitly overridden."""
    if not config.enabled:
        return False
    if debug:
        return True
    if config.allow_without_debug:
        logger.warning(
            "BranchKeeper is running with DEBUG off because "
            "BRANCHKEEPER['ALLOW_WITHOUT_DEBUG'] is True."
        )
        return True
    return False


def inactive_reason(config, debug):
    """Why BranchKeeper is inactive, or ``None`` when it may run."""
    if not config.enabled:
        return "BRANCHKEEPER['ENABLED'] is False"
    if not debug and not config.allow_without_debug:
        return "DEBUG is off"
    return None


def require_active(config, debug):
    """Refuse a state-changing command unless BranchKeeper is active."""
    reason = inactive_reason(config, debug)
    if reason is not None:
        hint = "Set BRANCHKEEPER['ENABLED'] = True." if not config.enabled else None
        raise BranchKeeperInactive(f"BranchKeeper is inactive: {reason}.", hint=hint)
    is_active(config, debug)  # logs the override warning
