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


class Frontmatter(unittest.TestCase):
    def test_description_is_quoted_when_it_holds_a_colon(self):
        """An unquoted ": " is invalid YAML, and `npx skills add` then skips the skill without a word."""
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills",
                               "construction-daily-report", "SKILL.md"), encoding="utf-8") as f:
            value = next(line for line in f if line.startswith("description: "))[len("description: "):].strip()
        self.assertTrue(value.startswith('"') and value.endswith('"') or ": " not in value)


if __name__ == "__main__":
    unittest.main()
