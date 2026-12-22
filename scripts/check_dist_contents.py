"""Fail when a built wheel or sdist holds temporary, cache or development-only files.

Usage: ``python scripts/check_dist_contents.py dist/*``

Each argument is a ``.whl`` or ``.tar.gz`` file. The script lists the members of
every archive and exits with 1 if any member is a cache, a temporary file, a
local environment file or a development-only file. It exits with 2 when it is
given nothing to check, or an archive that is a link, a directory, missing,
unreadable or outside the current directory, so a CI step cannot pass without
looking at anything. Standard library only.
"""

from __future__ import annotations

import fnmatch
import sys
import tarfile
import zipfile
from collections.abc import Iterable, Sequence
from pathlib import Path, PurePosixPath

#: Directory names that must not appear anywhere in a distribution.
FORBIDDEN_DIRS = frozenset(
    {
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".hypothesis",
        ".tox",
        ".nox",
        ".venv",
        "venv",
        "htmlcov",
        ".git",
        ".github",
        ".vscode",
        ".idea",
    }
)

#: Exact file names that must not appear anywhere in a distribution.
FORBIDDEN_NAMES = frozenset(
    {
        ".coverage",
        ".DS_Store",
        ".env",
        ".gitignore",
        ".gitattributes",
        "Thumbs.db",
    }
)

#: File name patterns (``fnmatch``) that must not appear in a distribution.
FORBIDDEN_PATTERNS = (
    "*.pyc",
    "*.pyo",
    "*.tmp",
    "*.swp",
    "*.bak",
    "*.orig",
    "*~",
    "*.env",
    ".env.*",
    ".coverage.*",
)


def member_problem(member: str) -> str | None:
    """Return why an archive member is not allowed, or ``None`` if it is fine.

    ``member`` is a path inside an archive, such as ``review_ledger/cli.py`` or
    ``review_ledger-0.2.0/tests/__init__.py``.
    """
    parts = PurePosixPath(member.replace("\\", "/")).parts
    for directory in parts[:-1]:
        if directory in FORBIDDEN_DIRS:
            return f"inside the {directory} directory"
    name = parts[-1] if parts else ""
    if name in FORBIDDEN_DIRS:
        return f"the {name} directory"
    if name in FORBIDDEN_NAMES:
        return f"{name} is a local or development file"
    for pattern in FORBIDDEN_PATTERNS:
        if fnmatch.fnmatchcase(name, pattern):
            return f"matches the {pattern} pattern"
    return None


def forbidden_members(members: Iterable[str]) -> list[tuple[str, str]]:
    """Return ``(member, reason)`` for every member that is not allowed."""
    found = []
    for member in members:
        reason = member_problem(member)
        if reason is not None:
            found.append((member, reason))
    return found


def checked_archive(path: Path, base: Path | None = None) -> Path:
    """Return the real path of ``path`` if it is a regular file below ``base``.

    ``base`` defaults to the current directory, where CI builds ``dist/``. A
    link, a directory, a missing file or a path outside ``base`` is refused, so
    a mistyped or hostile argument is never opened.
    """
    root = (Path.cwd() if base is None else base).resolve()
    if path.is_symlink():
        raise ValueError(f"is a link, not a regular file: {path}")
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(root):
        raise ValueError(f"is outside {root}: {path}")
    if not resolved.is_file():
        raise ValueError(f"is not a regular file: {path}")
    return resolved


def archive_members(path: Path) -> list[str]:
    """List the member names of a wheel (``.whl``) or a source archive (``.tar.gz``)."""
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            return archive.namelist()
    if path.name.endswith(".tar.gz"):
        with tarfile.open(path, "r:gz") as archive:
            return archive.getnames()
    raise ValueError(f"not a wheel or a .tar.gz source archive: {path}")


def main(argv: Sequence[str] | None = None, base: Path | None = None) -> int:
    """Check every archive named on the command line; return the exit code.

    Archives must be regular files below ``base`` (default: the current directory).
    """
    paths = [Path(arg) for arg in (sys.argv[1:] if argv is None else argv)]
    if not paths:
        print("check_dist_contents: no archives given", file=sys.stderr)
        return 2
    status = 0
    for path in paths:
        try:
            members = archive_members(checked_archive(path, base))
        except (OSError, ValueError, zipfile.BadZipFile, tarfile.TarError) as error:
            print(f"{path}: cannot read: {error}", file=sys.stderr)
            return 2
        bad = forbidden_members(members)
        if bad:
            status = 1
            for member, reason in bad:
                print(f"{path}: {member}: {reason}", file=sys.stderr)
        else:
            print(f"{path}: {len(members)} members, none forbidden")
    return status


if __name__ == "__main__":
    sys.exit(main())
