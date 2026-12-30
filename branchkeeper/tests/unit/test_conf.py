import dataclasses
import logging
from pathlib import Path

import pytest

from branchkeeper.conf import MAX_NAME_PREFIX_LENGTH, SCHEMA, is_active, load_config
from branchkeeper.exceptions import ConfigurationError


def test_defaults_load():
    config = load_config(None)
    assert config == load_config({})
    assert config.enabled is True
    assert config.allow_without_debug is False
    assert config.database.alias == "default"
    assert config.database.shared_branches == ("main",)
    assert config.database.clone_fallback == "dump"
    assert config.database.maintenance_db == "postgres"
    assert config.database.pg_dump is None
    assert config.storage.max_live_databases == 5
    assert config.git.migration_globs == ("**/migrations/*.py",)
    assert config.snapshot.directory is None
    assert config.snapshot.tables is None
    assert config.snapshot.exclude_tables == ()
    assert config.safety.lock_timeout_seconds == 60


def test_every_schema_key_reaches_the_config():
    config = load_config()
    for key, spec in SCHEMA.items():
        if isinstance(spec, dict):
            group = getattr(config, key.lower())
            assert {field.name for field in dataclasses.fields(group)} == {
                name.lower() for name in spec
            }
        else:
            assert hasattr(config, key.lower())


def test_partial_group_keeps_other_defaults():
    config = load_config({"DATABASE": {"SHARED_BRANCHES": ["main", "develop"]}})
    assert config.database.shared_branches == ("main", "develop")
    assert config.database.name_prefix == "branchkeeper"


def test_config_is_immutable():
    config = load_config()
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.database.alias = "other"


def test_unknown_top_level_key_suggests_a_match():
    with pytest.raises(ConfigurationError) as excinfo:
        load_config({"ENABLD": True})
    assert "BRANCHKEEPER has unknown key 'ENABLD'; did you mean 'ENABLED'?" in str(excinfo.value)


def test_unknown_nested_key_suggests_a_match():
    with pytest.raises(ConfigurationError) as excinfo:
        load_config({"DATABASE": {"NAME_PREFX": "bk"}})
    assert (
        "BRANCHKEEPER['DATABASE'] has unknown key 'NAME_PREFX'; did you mean 'NAME_PREFIX'?"
        in str(excinfo.value)
    )


def test_lowercase_key_suggests_the_uppercase_one():
    with pytest.raises(ConfigurationError) as excinfo:
        load_config({"storage": {}})
    assert "did you mean 'STORAGE'?" in str(excinfo.value)


def test_unknown_key_without_a_match_has_no_suggestion():
    with pytest.raises(ConfigurationError) as excinfo:
        load_config({"COLOUR": "blue"})
    message = str(excinfo.value)
    assert "unknown key 'COLOUR'" in message
    assert "did you mean" not in message


def test_all_problems_are_reported_together():
    with pytest.raises(ConfigurationError) as excinfo:
        load_config({"ENABLD": True, "STORAGE": {"MAX_LIVE_DATABASES": 0}})
    message = str(excinfo.value)
    assert "'ENABLD'" in message
    assert "['STORAGE']['MAX_LIVE_DATABASES'] must be at least 1" in message
    assert excinfo.value.code == "invalid-configuration"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"ENABLED": "yes"}, "BRANCHKEEPER['ENABLED'] must be True or False"),
        ({"ALLOW_WITHOUT_DEBUG": 1}, "['ALLOW_WITHOUT_DEBUG'] must be True or False"),
        ({"DATABASE": None}, "BRANCHKEEPER['DATABASE'] must be a dict"),
        ({"DATABASE": {"ALIAS": ""}}, "['DATABASE']['ALIAS'] must be a non-empty string"),
        ({"DATABASE": {"CLONE_FALLBACK": "copy"}}, "['CLONE_FALLBACK'] must be 'dump' or 'fail'"),
        ({"DATABASE": {"SHARED_BRANCHES": []}}, "['SHARED_BRANCHES'] must not be empty"),
        ({"DATABASE": {"SHARED_BRANCHES": "main"}}, "['SHARED_BRANCHES'] must be a list"),
        ({"DATABASE": {"SHARED_BRANCHES": ["main", ""]}}, "['SHARED_BRANCHES'] must contain only"),
        ({"DATABASE": {"SHARED_BRANCHES": ["main", "main"]}}, "must not contain duplicates"),
        ({"DATABASE": {"NAME_PREFIX": "Branch"}}, "['NAME_PREFIX'] must start with a lowercase"),
        ({"DATABASE": {"NAME_PREFIX": "bk-dev"}}, "['NAME_PREFIX'] must start with a lowercase"),
        ({"DATABASE": {"NAME_PREFIX": "1bk"}}, "['NAME_PREFIX'] must start with a lowercase"),
        (
            {"DATABASE": {"NAME_PREFIX": "b" * (MAX_NAME_PREFIX_LENGTH + 1)}},
            f"['NAME_PREFIX'] must be at most {MAX_NAME_PREFIX_LENGTH} characters",
        ),
        ({"DATABASE": {"PG_DUMP": ""}}, "['PG_DUMP'] must be a non-empty path"),
        ({"STORAGE": {"MAX_LIVE_DATABASES": 0}}, "['MAX_LIVE_DATABASES'] must be at least 1"),
        ({"STORAGE": {"HIBERNATE_AFTER_DAYS": 1.5}}, "['HIBERNATE_AFTER_DAYS'] must be an integer"),
        (
            {"STORAGE": {"DELETE_HIBERNATED_AFTER_DAYS": -1}},
            "['DELETE_HIBERNATED_AFTER_DAYS'] must be at least 1",
        ),
        ({"GIT": {"MIGRATION_GLOBS": []}}, "['MIGRATION_GLOBS'] must not be empty"),
        ({"SNAPSHOT": {"DIRECTORY": 42}}, "['SNAPSHOT']['DIRECTORY'] must be a non-empty path"),
        ({"SNAPSHOT": {"TABLES": []}}, "['TABLES'] must be None for a full snapshot"),
        ({"SNAPSHOT": {"EXCLUDE_TABLES": [None]}}, "['EXCLUDE_TABLES'] must contain only"),
        ({"SNAPSHOT": {"RETENTION": True}}, "['RETENTION'] must be an integer"),
        ({"SAFETY": {"LOCK_TIMEOUT_SECONDS": 0}}, "['LOCK_TIMEOUT_SECONDS'] must be greater than 0"),
        ({"SAFETY": {"LOCK_TIMEOUT_SECONDS": "60"}}, "['LOCK_TIMEOUT_SECONDS'] must be a number"),
    ],
)
def test_invalid_value_names_the_key(raw, expected):
    with pytest.raises(ConfigurationError) as excinfo:
        load_config(raw)
    assert expected in str(excinfo.value)


def test_name_prefix_at_the_limit_is_accepted():
    prefix = "b" * MAX_NAME_PREFIX_LENGTH
    assert load_config({"DATABASE": {"NAME_PREFIX": prefix}}).database.name_prefix == prefix


def test_tables_none_means_full_snapshot_and_a_list_selects():
    assert load_config({"SNAPSHOT": {"TABLES": None}}).snapshot.tables is None
    config = load_config({"SNAPSHOT": {"TABLES": ["notes_note"]}})
    assert config.snapshot.tables == ("notes_note",)


@pytest.mark.parametrize("value", ["snapshots", Path("snapshots")])
def test_paths_accept_strings_and_path_objects(value):
    config = load_config({"SNAPSHOT": {"DIRECTORY": value}, "DATABASE": {"PG_DUMP": value}})
    assert config.snapshot.directory == Path("snapshots")
    assert config.database.pg_dump == Path("snapshots")


def test_lock_timeout_accepts_a_float():
    assert load_config({"SAFETY": {"LOCK_TIMEOUT_SECONDS": 2.5}}).safety.lock_timeout_seconds == 2.5


@pytest.mark.parametrize(
    ("allow_without_debug", "debug", "active", "warns"),
    [
        (False, True, True, False),
        (False, False, False, False),
        (True, True, True, False),
        (True, False, True, True),
    ],
)
def test_debug_gate(caplog, allow_without_debug, debug, active, warns):
    config = load_config({"ALLOW_WITHOUT_DEBUG": allow_without_debug})
    with caplog.at_level(logging.WARNING, logger="branchkeeper"):
        assert is_active(config, debug) is active
    assert ("ALLOW_WITHOUT_DEBUG" in caplog.text) is warns


def test_override_warns_on_every_call(caplog):
    config = load_config({"ALLOW_WITHOUT_DEBUG": True})
    with caplog.at_level(logging.WARNING, logger="branchkeeper"):
        is_active(config, debug=False)
        is_active(config, debug=False)
    assert len(caplog.records) == 2


@pytest.mark.parametrize("debug", [True, False])
def test_disabled_is_never_active(debug):
    config = load_config({"ENABLED": False, "ALLOW_WITHOUT_DEBUG": True})
    assert is_active(config, debug) is False
