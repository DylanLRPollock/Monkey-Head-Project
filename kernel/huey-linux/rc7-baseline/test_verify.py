import contextlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import verify


class VerifyTest(unittest.TestCase):
    def test_mixed_case_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / ".config"
            cfg.write_text("# CONFIG_SND_SOC_CS35L41_LIB is not set\n"
                           "CONFIG_SND_SOC_SOF_HDA_MLINK=y\n"
                           "CONFIG_TestMixed=y\n")
            expected = verify.read_config(cfg)
            self.assertEqual(expected["CONFIG_TestMixed"], "y")
            self.assertEqual(expected["CONFIG_SND_SOC_CS35L41_LIB"], "n")
            cfg.write_text(cfg.read_text().replace("CONFIG_TestMixed=y",
                                                   "# CONFIG_TestMixed is not set"))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(verify.print_diff(expected, verify.read_config(cfg)), 1)
            self.assertIn("CONFIG_TestMixed: y -> n", out.getvalue())

    def test_git_ignores_outer_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            outer = Path(tmp) / "outer"
            scratch = Path(tmp) / "scratch"
            for repo in (outer, scratch):
                verify.run("git", "init", "-q", str(repo))
            with patch.dict(os.environ, {"GIT_DIR": str(outer / ".git"),
                                         "GIT_WORK_TREE": str(outer),
                                         "GIT_INDEX_FILE": str(outer / "bogus-index"),
                                         "HUEY_TEST_VALUE": "preserved"}):
                env = verify.scratch_environment()
                self.assertEqual(env["HUEY_TEST_VALUE"], "preserved")
                git_dir = subprocess.check_output(
                    ("git", "rev-parse", "--absolute-git-dir"),
                    cwd=scratch, env=env, text=True).strip()
                self.assertEqual(Path(git_dir), scratch / ".git")
                self.assertNotIn("GIT_INDEX_FILE", env)
                self.assertEqual(os.environ["GIT_DIR"], str(outer / ".git"))


if __name__ == "__main__":
    unittest.main()
