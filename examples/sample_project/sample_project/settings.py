import os
from pathlib import Path

import branchkeeper

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = "sample-project-not-secret"
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = []

INSTALLED_APPS = [
    "branchkeeper",
    "notes",
]

ROOT_URLCONF = "sample_project.urls"

# Host, port, user and password are left empty so libpq reads them from
# PGHOST, PGPORT, PGUSER and PGPASSWORD.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "sample_project",
    }
}

BRANCHKEEPER = {}

DATABASES = branchkeeper.configure_databases(
    DATABASES, config=BRANCHKEEPER, debug=DEBUG, base_dir=BASE_DIR
)

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
