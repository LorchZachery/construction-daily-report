import json
import os
import re
import unittest

from helpers import HERE

ROOT = os.path.join(HERE, "..")
SKILL = os.path.join(ROOT, "skills", "construction-daily-report")


class Structure(unittest.TestCase):
    def test_frontmatter_versions_footer(self):
        with open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(re.search(r"^name: (.*)$", text, re.M).group(1), "construction-daily-report")
        desc = re.search(r"^description: (.*)$", text, re.M).group(1)
        self.assertLessEqual(len(desc), 1024)
        self.assertNotRegex(desc, "[<>]")
        v = re.search(r'version: "([\d.]+)"', text).group(1)
        with open(os.path.join(ROOT, ".claude-plugin", "plugin.json")) as f:
            self.assertEqual(json.load(f)["version"], v)
        with open(os.path.join(ROOT, ".claude-plugin", "marketplace.json")) as f:
            self.assertEqual(json.load(f)["plugins"][0]["version"], v)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
            last = f.read().rstrip().splitlines()[-1]
        self.assertEqual(last, "<sub>Made by Lorch Labs LLC · [lorchlabs.com](https://lorchlabs.com) · "
                               "[admin@lorchlabs.com](mailto:admin@lorchlabs.com)</sub>")

    def test_scripts_named_in_skill_md_exist(self):
        with open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        for name in set(re.findall(r"scripts/(\w+\.py)", text)) | set(re.findall(r"references/([\w-]+\.md)", text)):
            folder = "scripts" if name.endswith(".py") else "references"
            self.assertTrue(os.path.exists(os.path.join(SKILL, folder, name)), name)


if __name__ == "__main__":
    unittest.main()
