import subprocess
import sys
import unittest
from pathlib import Path


class SecretScanTests(unittest.TestCase):
    def test_repository_contains_no_real_model_credentials(self):
        root = Path(__file__).resolve().parent.parent
        result = subprocess.run(
            [sys.executable, str(root / "scripts" / "check_no_secrets.py"), str(root)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
