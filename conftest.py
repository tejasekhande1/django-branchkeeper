import os

import pytest


def pytest_collection_modifyitems(config, items):
    if os.environ.get("BRANCHKEEPER_TEST_POSTGRES"):
        return
    skip = pytest.mark.skip(reason="set BRANCHKEEPER_TEST_POSTGRES to run PostgreSQL tests")
    for item in items:
        if "postgres" in item.keywords:
            item.add_marker(skip)
