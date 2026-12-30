"""Git-aware database state manager for Django projects."""

from branchkeeper.database.connections import configure_databases

__all__ = ["configure_databases"]

__version__ = "0.1.0.dev0"
