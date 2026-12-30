"""Minimal settings for unit tests. Integration tests use the sample project."""

SECRET_KEY = "branchkeeper-unit-tests"
DEBUG = True
USE_TZ = True

INSTALLED_APPS = [
    "branchkeeper",
]

DATABASES = {}
