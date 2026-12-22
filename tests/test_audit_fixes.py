import os
import tempfile
import unittest

from helpers import run


class InspectExport(unittest.TestCase):
    def test_folder_or_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            for p in (d, os.path.join(d, "nope.csv")):
                r = run("inspect_export.py", p)
                self.assertNotIn("Traceback", str(r))
                self.assertIn("Error: ", str(r))


if __name__ == "__main__":
    unittest.main()
