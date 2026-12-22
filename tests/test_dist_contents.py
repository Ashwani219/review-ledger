"""Tests for scripts/check_dist_contents.py, which guards the built distributions."""

from __future__ import annotations

import importlib.util
import io
import tarfile
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_dist_contents.py"


def load_script():
    """Import the script by path; ``scripts/`` is not a package."""
    spec = importlib.util.spec_from_file_location("check_dist_contents", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(SCRIPT.is_file(), "scripts/ is not part of the source distribution")
class DistContentsTests(unittest.TestCase):
    """The check accepts a normal package and rejects cache and development files."""

    def setUp(self) -> None:
        self.mod = load_script()

    def write_wheel(self, directory: Path, names: list[str]) -> Path:
        path = directory / "demo-0.1-py3-none-any.whl"
        with zipfile.ZipFile(path, "w") as archive:
            for name in names:
                archive.writestr(name, "x")
        return path

    def write_sdist(self, directory: Path, names: list[str]) -> Path:
        path = directory / "demo-0.1.tar.gz"
        with tarfile.open(path, "w:gz") as archive:
            for name in names:
                data = b"x"
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        return path

    def test_normal_package_files_are_allowed(self) -> None:
        for name in (
            "review_ledger/__init__.py",
            "review_ledger/providers/base.py",
            "review_ledger-0.2.0.dist-info/METADATA",
            "review_ledger-0.2.0/PKG-INFO",
            "review_ledger-0.2.0/review_ledger.egg-info/SOURCES.txt",
            "review_ledger-0.2.0/tests/fixtures/sarif-schema-2.1.0.json",
            "review_ledger-0.2.0/examples/config.json",
        ):
            with self.subTest(name=name):
                self.assertIsNone(self.mod.member_problem(name))

    def test_cache_directories_are_rejected_at_any_depth(self) -> None:
        for name in (
            "review_ledger/__pycache__/cli.cpython-312.pyc",
            "pkg-0.1/.pytest_cache/README.md",
            "pkg-0.1/tests/.ruff_cache/0.6.0/x",
            "pkg-0.1/.mypy_cache/3.12/x.json",
        ):
            with self.subTest(name=name):
                self.assertIsNotNone(self.mod.member_problem(name))

    def test_development_and_local_files_are_rejected(self) -> None:
        for name in (
            "pkg-0.1/.github/workflows/ci.yml",
            "pkg-0.1/.git/config",
            "pkg-0.1/.vscode/settings.json",
            "pkg-0.1/.idea/workspace.xml",
            "pkg-0.1/.env",
            "pkg-0.1/prod.env",
            "pkg-0.1/.env.local",
            "pkg-0.1/.DS_Store",
            "pkg-0.1/.coverage",
            "pkg-0.1/.coverage.host.1234",
            "pkg-0.1/.gitignore",
        ):
            with self.subTest(name=name):
                self.assertIsNotNone(self.mod.member_problem(name))

    def test_temporary_files_are_rejected(self) -> None:
        for name in ("pkg/mod.pyc", "pkg/a.tmp", "pkg/.a.swp", "pkg/a.bak", "pkg/a.orig", "pkg/a.py~"):
            with self.subTest(name=name):
                self.assertIsNotNone(self.mod.member_problem(name))

    def test_names_that_only_look_similar_are_allowed(self) -> None:
        for name in ("pkg/github.py", "pkg/environment.py", "pkg/coverage_report.py", "pkg/venv_notes.txt"):
            with self.subTest(name=name):
                self.assertIsNone(self.mod.member_problem(name))

    def test_forbidden_members_reports_every_bad_member(self) -> None:
        found = self.mod.forbidden_members(["pkg/ok.py", "pkg/__pycache__/ok.pyc", "pkg/.env", "pkg/b.py"])
        self.assertEqual([member for member, _ in found], ["pkg/__pycache__/ok.pyc", "pkg/.env"])

    def test_clean_wheel_and_sdist_pass(self) -> None:
        with TemporaryDirectory() as tmp:
            wheel = self.write_wheel(Path(tmp), ["pkg/__init__.py", "pkg-0.1.dist-info/METADATA"])
            sdist = self.write_sdist(Path(tmp), ["pkg-0.1/PKG-INFO", "pkg-0.1/pkg/__init__.py"])
            self.assertEqual(self.mod.main([str(wheel), str(sdist)], base=Path(tmp)), 0)

    def test_wheel_with_a_cache_file_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            wheel = self.write_wheel(Path(tmp), ["pkg/__init__.py", "pkg/__pycache__/x.pyc"])
            self.assertEqual(self.mod.main([str(wheel)], base=Path(tmp)), 1)

    def test_sdist_with_a_development_file_fails(self) -> None:
        with TemporaryDirectory() as tmp:
            sdist = self.write_sdist(Path(tmp), ["pkg-0.1/PKG-INFO", "pkg-0.1/.github/workflows/ci.yml"])
            self.assertEqual(self.mod.main([str(sdist)], base=Path(tmp)), 1)

    def test_no_archives_and_unreadable_archives_are_errors(self) -> None:
        self.assertEqual(self.mod.main([]), 2)
        with TemporaryDirectory() as tmp:
            bad = Path(tmp) / "broken.whl"
            bad.write_bytes(b"not a zip file")
            self.assertEqual(self.mod.main([str(bad)], base=Path(tmp)), 2)
            other = Path(tmp) / "notes.txt"
            other.write_text("x")
            self.assertEqual(self.mod.main([str(other)], base=Path(tmp)), 2)

    def test_archives_outside_the_base_folder_are_refused(self) -> None:
        with TemporaryDirectory() as outer, TemporaryDirectory() as inner:
            wheel = self.write_wheel(Path(outer), ["pkg/__init__.py"])
            self.assertEqual(self.mod.main([str(wheel)], base=Path(inner)), 2)
            self.assertEqual(self.mod.main([str(wheel)], base=Path(outer)), 0)

    def test_dot_dot_paths_that_leave_the_base_folder_are_refused(self) -> None:
        with TemporaryDirectory() as tmp:
            base = Path(tmp) / "base"
            base.mkdir()
            self.write_wheel(Path(tmp), ["pkg/__init__.py"])
            escaping = base / ".." / "demo-0.1-py3-none-any.whl"
            self.assertEqual(self.mod.main([str(escaping)], base=base), 2)

    def test_missing_files_and_directories_are_refused(self) -> None:
        with TemporaryDirectory() as tmp:
            (Path(tmp) / "folder.whl").mkdir()
            self.assertEqual(self.mod.main([str(Path(tmp) / "gone.whl")], base=Path(tmp)), 2)
            self.assertEqual(self.mod.main([str(Path(tmp) / "folder.whl")], base=Path(tmp)), 2)

    def test_links_are_refused(self) -> None:
        with TemporaryDirectory() as tmp:
            wheel = self.write_wheel(Path(tmp), ["pkg/__init__.py"])
            link = Path(tmp) / "link.whl"
            try:
                link.symlink_to(wheel)
            except (OSError, NotImplementedError):
                self.skipTest("this system does not allow creating links")
            self.assertEqual(self.mod.main([str(link)], base=Path(tmp)), 2)


if __name__ == "__main__":
    unittest.main()
