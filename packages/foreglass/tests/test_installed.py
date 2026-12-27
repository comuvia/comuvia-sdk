"""Checks against an installed foreglass distribution (standard library only).

The two distribution checks run only when the imported foreglass is the installed distribution's own
copy; from a source tree they skip, and the installed smoke check runs them.
"""

import importlib.metadata
import re
import types
import unittest
from pathlib import Path

import foreglass


def _imported_from_the_distribution() -> bool:
    try:
        distribution = importlib.metadata.distribution("foreglass")
    except importlib.metadata.PackageNotFoundError:
        return False
    installed = Path(distribution.locate_file("foreglass/__init__.py")).resolve()
    return installed == Path(foreglass.__file__).resolve()


INSTALLED = _imported_from_the_distribution()


class InstalledSkeletonTest(unittest.TestCase):
    @unittest.skipUnless(INSTALLED, "foreglass is imported from a source tree, not an installed distribution")
    def test_version_matches_distribution_metadata(self):
        self.assertEqual(foreglass.__version__, importlib.metadata.version("foreglass"))

    @unittest.skipUnless(INSTALLED, "foreglass is imported from a source tree, not an installed distribution")
    def test_depends_only_on_core(self):
        requires = importlib.metadata.requires("foreglass") or []
        self.assertEqual(len(requires), 1, requires)
        name, specifiers = re.fullmatch(r"([A-Za-z0-9_.-]+)\s*(.*)", requires[0]).groups()
        self.assertEqual(name, "comuvia")
        self.assertEqual(sorted(specifiers.replace(" ", "").split(",")), ["<0.2", ">=0.1.0"])

    def test_exports_only_declared_api(self):
        modules = {name for name, value in vars(foreglass).items() if isinstance(value, types.ModuleType)}
        public = {name for name in vars(foreglass) if not name.startswith("_")} - modules
        self.assertEqual(public, set(foreglass.__all__))


if __name__ == "__main__":
    unittest.main()
