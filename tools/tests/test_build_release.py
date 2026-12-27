"""Offline tests for package-namespaced and legacy release line resolution in tools/build_release.py."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_release as br  # noqa: E402


class BuildReleaseNamespaceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="build-release-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.versions = {"comuvia": "0.2.0", "foreglass": "0.2.0"}

    def test_namespaced_selector_disambiguates_same_version(self) -> None:
        (self.root / "release" / "comuvia-0.2.0").mkdir(parents=True)
        (self.root / "release" / "foreglass-0.2.0").mkdir(parents=True)

        rid_c, dir_c = br.resolve_release_dir("comuvia-0.2.0", repo=self.root, versions=self.versions)
        rid_f, dir_f = br.resolve_release_dir("foreglass-0.2.0", repo=self.root, versions=self.versions)
        self.assertEqual((rid_c, dir_c), ("comuvia-0.2.0", self.root / "release" / "comuvia-0.2.0"))
        self.assertEqual((rid_f, dir_f), ("foreglass-0.2.0", self.root / "release" / "foreglass-0.2.0"))

    def test_bare_version_prefers_legacy_then_unique_namespaced(self) -> None:
        versions = {"comuvia": "0.1.6", "foreglass": "0.3.0"}
        (self.root / "release" / "0.1.6").mkdir(parents=True)
        (self.root / "release" / "foreglass-0.3.0").mkdir(parents=True)

        rid_legacy, dir_legacy = br.resolve_release_dir("0.1.6", repo=self.root, versions=versions)
        self.assertEqual((rid_legacy, dir_legacy), ("0.1.6", self.root / "release" / "0.1.6"))

        rid_ns, dir_ns = br.resolve_release_dir("0.3.0", repo=self.root, versions=versions)
        self.assertEqual((rid_ns, dir_ns), ("foreglass-0.3.0", self.root / "release" / "foreglass-0.3.0"))

    def test_unknown_package_or_wrong_version_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            br.resolve_release_dir("unknown-0.2.0", repo=self.root, versions=self.versions)
        with self.assertRaises(SystemExit):
            br.resolve_release_dir("comuvia-9.9.9", repo=self.root, versions=self.versions)
        with self.assertRaises(SystemExit):
            br.resolve_release_dir("9.9.9", repo=self.root, versions=self.versions)


if __name__ == "__main__":
    unittest.main()
