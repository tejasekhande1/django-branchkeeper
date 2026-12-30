from django.apps import apps

import branchkeeper


def test_version_is_set():
    assert branchkeeper.__version__


def test_app_is_registered():
    config = apps.get_app_config("branchkeeper")
    assert config.name == "branchkeeper"
