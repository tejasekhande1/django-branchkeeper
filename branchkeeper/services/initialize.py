from dataclasses import dataclass, field
from pathlib import Path

from branchkeeper.conf import load_config, require_active
from branchkeeper.git.repository import GitRepository
from branchkeeper.services.registry import Registry, registry_path, state_dir


@dataclass(frozen=True)
class InitResult:
    registry_path: Path
    repository_key: str
    created: bool  # False when the registry already existed
    snapshot_dir: Path
    warnings: list[str] = field(default_factory=list)


def snapshot_directory(config, repository_root, common_dir):
    """Where snapshots go: the configured directory, relative to the repository root."""
    directory = config.snapshot.directory
    if directory is None:
        return state_dir(common_dir) / "snapshots"
    if not directory.is_absolute():
        directory = Path(repository_root) / directory
    return directory


def is_exposed_to_git(repo, path, repository_root, common_dir):
    """Whether ``path`` is in the working tree and could be committed.

    Paths inside the Git directory are never tracked, although
    ``git check-ignore`` reports them as not ignored.
    """
    path = Path(path).resolve()
    if path.is_relative_to(Path(common_dir).resolve()):
        return False
    return path.is_relative_to(Path(repository_root).resolve()) and not repo.is_ignored(path)


def initialize(raw_config, *, debug, base_dir):
    """Create the local state directory and registry. Creates no database.

    Safe to run again: an existing registry keeps its repository key.
    """
    config = load_config(raw_config)
    require_active(config, debug)
    repo = GitRepository(base_dir)
    root, common_dir = repo.locate()

    path = registry_path(common_dir)
    created = not path.exists()
    with Registry.initialize(path) as registry:
        repository_key = registry.repository_key

    warnings = []
    snapshots = snapshot_directory(config, root, common_dir)
    snapshots.mkdir(mode=0o700, parents=True, exist_ok=True)
    if is_exposed_to_git(repo, snapshots, root, common_dir):
        warnings.append(
            f"The snapshot directory {snapshots} is inside the working tree and not "
            "ignored by Git. Snapshots can contain personal data; add it to .gitignore."
        )
    return InitResult(
        registry_path=path,
        repository_key=repository_key,
        created=created,
        snapshot_dir=snapshots,
        warnings=warnings,
    )
