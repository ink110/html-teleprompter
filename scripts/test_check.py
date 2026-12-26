import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).with_name("teleprompter_sync.py")


class OfflineCheck(unittest.TestCase):
    def check(self, *args):
        return subprocess.run([sys.executable, "-B", str(CLI), "--check", *args],
                              text=True, capture_output=True, timeout=5)

    def test_demo(self):
        self.assertEqual(self.check().returncode, 0)

    def test_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "notes.md"
            self.assertIn("不存在", self.check("--notes", str(p)).stdout)
            p.write_text("## 01\n内容\n## 01\n替换\n## 02\n【待补充第 02 页口播】\n## 04\n溢出", encoding="utf8")
            result = self.check("--notes", str(p), "--make-launcher")
            self.assertEqual(result.returncode, 1)
            for word in ["重复页码 01", "第 02 页口播", "第 03 页口播", "没有第 04 页"]:
                self.assertIn(word, result.stdout)
            self.assertNotIn("内容", result.stdout)


if __name__ == "__main__":
    unittest.main()
