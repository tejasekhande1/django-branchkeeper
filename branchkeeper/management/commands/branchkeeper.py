import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from branchkeeper.database.connections import get_resolution
from branchkeeper.exceptions import BranchKeeperError
from branchkeeper.services.doctor import Outcome, run_checks
from branchkeeper.services.initialize import initialize
from branchkeeper.services.status import collect_status


class Command(BaseCommand):
    help = "Keep each Git branch on a database whose schema matches its migrations."

    # BranchKeeper's own system check blocks `migrate` on the wrong database;
    # it must not block the command that fixes the problem.
    requires_system_checks = []

    def add_arguments(self, parser):
        subcommands = parser.add_subparsers(dest="subcommand", required=True, title="subcommands")
        subcommands.add_parser("init", help="Create the local registry. Creates no database.")
        subcommands.add_parser("status", help="Show the current branch and its database.")
        subcommands.add_parser("doctor", help="Check that BranchKeeper can work here.")

    def handle(self, *args, subcommand, **options):
        try:
            getattr(self, f"handle_{subcommand}")()
        except BranchKeeperError as error:
            raise CommandError(str(error)) from error

    def context(self):
        return {
            "raw_config": getattr(settings, "BRANCHKEEPER", None),
            "debug": settings.DEBUG,
            "base_dir": getattr(settings, "BASE_DIR", None) or os.getcwd(),
        }

    def handle_init(self):
        context = self.context()
        result = initialize(context["raw_config"], debug=context["debug"], base_dir=context["base_dir"])
        if result.created:
            self.stdout.write(self.style.SUCCESS(f"Initialized BranchKeeper at {result.registry_path}"))
        else:
            self.stdout.write(f"BranchKeeper is already initialized at {result.registry_path}")
        self.stdout.write(f"Repository key: {result.repository_key}")
        self.stdout.write(f"Snapshots:      {result.snapshot_dir}")
        for warning in result.warnings:
            self.stdout.write(self.style.WARNING(f"Warning: {warning}"))
        self.stdout.write("No database was created or changed.")

    def handle_status(self):
        status = collect_status(
            **self.context(),
            databases=settings.DATABASES,
            process_resolution=get_resolution(),
        )
        repository = str(status.repository_root)
        if status.remote:
            repository += f" ({status.remote})"
        if status.branch is None:
            branch = "(detached HEAD)"
        else:
            branch = status.branch
        if status.commit:
            branch += f" at {status.commit[:12]}"
        if status.current_database is None:
            current = "-"
        elif status.current_from_record:
            current = f"{status.current_database} (from the branch record)"
        else:
            current = f"{status.current_database} (shared database; branch has no record yet)"

        rows = [
            ("Repository", repository),
            ("Worktree", f"{status.repository_root} (key {status.worktree_key})"),
            ("Branch", branch),
            ("Repository key", status.repository_key or "- (not initialized)"),
            ("Registry", status.registry_path),
            ("Active", "yes" if status.inactive_reason is None else f"no: {status.inactive_reason}"),
            (f"Settings use ({status.alias})", status.settings_database or "-"),
            ("Branch resolves to", current),
        ]
        width = max(len(label) for label, _ in rows) + 1
        for label, value in rows:
            self.stdout.write(f"{label + ':':<{width}} {value}")
        for warning in status.warnings:
            self.stdout.write(self.style.WARNING(f"Warning: {warning}"))

    def handle_doctor(self):
        context = self.context()
        checks = run_checks(
            context["raw_config"],
            debug=context["debug"],
            base_dir=context["base_dir"],
            process_resolution=get_resolution(),
        )
        styles = {
            Outcome.OK: self.style.SUCCESS,
            Outcome.WARN: self.style.WARNING,
            Outcome.FAIL: self.style.ERROR,
        }
        for check in checks:
            self.stdout.write(styles[check.outcome](f"[{check.outcome:<4}] ") + check.message)
            if check.hint:
                self.stdout.write(f"       {check.hint}")
        failures = sum(check.outcome is Outcome.FAIL for check in checks)
        if failures:
            self.stdout.flush()  # keep the checks above the error when output is piped
            raise CommandError(f"doctor found {failures} problem(s).", returncode=1)
