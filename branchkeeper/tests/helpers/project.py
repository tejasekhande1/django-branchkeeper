import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

from branchkeeper.tests.helpers.git import GitRepo

SAMPLE_PROJECT = Path(__file__).resolve().parents[3] / "examples" / "sample_project"
SETTINGS_MODULE = "sample_project.settings"

MIGRATION_TEMPLATE = """\
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = {dependencies!r}

    operations = [
{operations}
    ]
"""


class SampleProject(GitRepo):
    @classmethod
    def copy_into(cls, repo):
        shutil.copytree(
            SAMPLE_PROJECT,
            repo.path,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        project = cls(repo.path)
        project.commit_all("add sample project")
        return project

    def migrations_dir(self, app):
        return self.path / app / "migrations"

    def latest_migration(self, app):
        names = sorted(
            path.stem
            for path in self.migrations_dir(app).glob("[0-9]*.py")
        )
        return names[-1] if names else None

    def add_migration(self, app, name, operations_source, *, depends_on=None):
        """Write ``<app>/migrations/<name>.py`` and return its path.

        ``operations_source`` is the Python source of one or more operations,
        separated by commas, as they would appear inside ``operations = [...]``.
        The migration depends on the app's latest migration unless
        ``depends_on`` names another one.
        """
        parent = depends_on or self.latest_migration(app)
        dependencies = [(app, parent)] if parent else []
        operations = textwrap.indent(textwrap.dedent(operations_source).strip(), " " * 8)
        path = self.migrations_dir(app) / f"{name}.py"
        path.write_text(
            MIGRATION_TEMPLATE.format(dependencies=dependencies, operations=operations + ",")
        )
        return path

    def run_manage(self, *args, env=None, check=True):
        """Run ``manage.py`` in a subprocess from the project root."""
        full_env = {**os.environ, "DJANGO_SETTINGS_MODULE": SETTINGS_MODULE, **(env or {})}
        result = subprocess.run(
            [sys.executable, "manage.py", *args],
            cwd=self.path,
            env=full_env,
            capture_output=True,
            text=True,
        )
        if check and result.returncode != 0:
            raise AssertionError(
                f"manage.py {' '.join(args)} exited with {result.returncode}\n"
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
            )
        return result
