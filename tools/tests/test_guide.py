"""Run the Python blocks of the 0.1 records guide, in order and in one session, against the source."""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GUIDE = REPO / "documentation" / "guides" / "working-with-0.1-records.md"
BLOCK = re.compile(r"^```python\n(.*?)^```$", re.MULTILINE | re.DOTALL)


class GuideTest(unittest.TestCase):
    def test_every_python_block_runs(self):
        blocks = BLOCK.findall(GUIDE.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(blocks), 9)
        source = REPO / "packages" / "comuvia" / "src"
        script = f"import sys\nsys.path.insert(0, {str(source)!r})\n" + "\n".join(blocks)
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "guide.py"
            path.write_text(script, encoding="utf-8", newline="")
            done = subprocess.run([sys.executable, "-I", "-B", str(path)], capture_output=True, text=True, cwd=work)
        self.assertEqual((done.returncode, done.stderr), (0, ""))


if __name__ == "__main__":
    unittest.main()
