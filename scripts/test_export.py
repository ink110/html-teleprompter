"""Run local export, preview and check commands against disposable slide decks."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from teleprompter_sync import load_deck_and_notes

SCRIPTS = Path(__file__).resolve().parent


class SafeExport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.deck = self.folder / "分享 演示.html"
        self.notes = self.folder / "分享 演示-口播稿.md"
        self.revision = self.folder / "分享 演示-口播稿-2.md"
        self.slides("开场", "结束")
        self.draft = "## 01 · 开场\n**手改开场**\n\n---\n\n## 02 · 结束\n手改结尾。\n"

    def slides(self, *titles):
        self.deck.write_text("".join(
            f'<section class="slide"><h2>{title}</h2></section>' for title in titles
        ), encoding="utf-8")

    def cli(self, *args, check=False, expected=0):
        tool = SCRIPTS / ("teleprompter_sync.py" if check else "export_notes_md.py")
        command = [sys.executable, "-B", str(tool), "--html", str(self.deck)]
        if check:
            command.append("--check")
        proc = subprocess.run([*command, *map(str, args)], cwd=self.folder, text=True,
                              capture_output=True, timeout=5)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def snapshot(self):
        return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.folder.iterdir()}

    def test_first_export_then_edit_and_export_twice(self):
        original = self.deck.read_bytes()
        self.cli()
        self.assertIn("【待补充第 02 页口播】", self.notes.read_text(encoding="utf-8"))
        self.notes.write_bytes(b"\xef\xbb\xbf" + self.draft.replace("\n", "\r\n").encode())
        before = self.snapshot()
        for _ in range(2):
            self.assertIn("复用", self.cli())
        self.cli(check=True)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.deck.read_bytes(), original)

    def test_finds_existing_alternate_names_like_phone(self):
        for suffix in ("-notes.md", ".notes.md"):
            with self.subTest(suffix=suffix):
                alt = self.folder / (self.deck.stem + suffix)
                alt.write_text(self.draft, encoding="utf-8")
                before = self.snapshot()
                self.assertIn(alt.name, self.cli())
                self.assertEqual(self.snapshot(), before)
                self.cli(check=True)
                alt.unlink()

    def test_insert_page_and_edit_candidate(self):
        self.notes.write_text(self.draft, encoding="utf-8")
        self.slides("开场", "问题", "结束")
        before = self.snapshot()
        preview = self.cli("--inspect")
        self.assertIn("标题不同", preview)
        self.assertIn("第 02 页待补充", preview)
        self.assertIn("迁移 02 → 03", preview)
        self.assertEqual(before, self.snapshot())
        result = self.cli()
        self.assertLess(result.index("标题不同"), result.index("另存"))
        self.assertIn("迁移 02 → 03", result)
        self.assertEqual(self.notes.read_text(encoding="utf-8"), self.draft)
        self.assertIn("第 02 页口播", self.cli("--notes", self.revision, check=True, expected=1))
        draft = self.revision.read_text(encoding="utf-8")
        self.assertIn("**手改开场**", draft)
        self.assertIn("## 03 · 结束\n\n手改结尾。", draft)
        before = self.snapshot()
        self.assertIn("相同的候选稿", self.cli())
        self.assertEqual(before, self.snapshot())
        updated = draft.replace("【待补充第 02 页口播】", "新问题。")
        self.revision.write_text(updated, encoding="utf-8")
        self.cli("--notes", self.revision, check=True)
        self.cli()
        self.assertEqual(self.revision.read_text(encoding="utf-8"), updated)
        self.assertTrue((self.folder / "分享 演示-口播稿-3.md").exists())
        _, slides, _ = load_deck_and_notes(str(self.deck), str(self.revision))
        self.assertEqual([s["notePlain"] for s in slides], ["手改开场", "新问题。", "手改结尾。"])

    def test_reorder_without_changing_count(self):
        self.notes.write_text(self.draft, encoding="utf-8")
        self.slides("结束", "开场")
        self.assertIn("核对顺序", self.cli(check=True, expected=1))
        self.cli()
        self.cli("--notes", self.revision, check=True)
        self.assertIn("## 01 · 结束\n\n手改结尾。", self.revision.read_text(encoding="utf-8"))

    def test_removed_page_remains_in_original(self):
        self.notes.write_text(self.draft, encoding="utf-8")
        self.slides("开场")
        self.assertIn("没有第 02 页", self.cli())
        self.assertNotIn("手改结尾", self.revision.read_text(encoding="utf-8"))
        self.assertEqual(self.notes.read_text(encoding="utf-8"), self.draft)

    def test_duplicate_title_or_untitled_pages_are_not_guessed(self):
        for old, new in [(self.draft, ("开场", "开场", "结束")),
                         (self.draft.replace("结束", "开场"), ("开场", "结束")),
                         (self.draft.replace("开场", "第 1 页"), ("第 1 页", "问题", "结束")),
                         (self.draft.replace(" · 开场", ""), ("开场", "问题", "结束"))]:
            with self.subTest(titles=new):
                self.notes.write_text(old, encoding="utf-8")
                self.slides(*new)
                self.assertIn("未迁移", self.cli())
                self.assertIn("【待补充第 01 页口播】", self.revision.read_text(encoding="utf-8"))
                self.revision.unlink()

    def test_new_embedded_notes_and_explicit_output(self):
        custom = self.folder / "排练稿.md"
        custom.write_text(self.draft, encoding="utf-8")
        with self.deck.open("a", encoding="utf-8") as stream:
            stream.write('<section class="slide"><h2>问题</h2><aside class="notes">欢迎提问</aside></section>')
        self.cli("--out", custom)
        self.assertEqual(custom.read_text(encoding="utf-8"), self.draft)
        self.assertFalse(self.notes.exists())
        candidate = self.folder / "排练稿-2.md"
        self.assertIn("欢迎提问", candidate.read_text(encoding="utf-8"))
        self.cli("--notes", candidate, check=True)

    def test_inspect_check_never_create_files_or_start_service(self):
        before = self.snapshot()
        self.cli("--inspect")
        self.assertEqual(json.loads(self.cli("--inspect-json"))["totalSlides"], 2)
        self.cli("--make-launcher", "--open-browser", check=True, expected=1)
        self.assertEqual(self.snapshot(), before)

    def test_reject_invalid_existing_notes_and_same_file(self):
        for bad in (b"", b"private text", b"## 1\na\n## 1\nb", b"## 0\na", b"\xff"):
            with self.subTest(bad=bad):
                self.notes.write_bytes(bad)
                before = self.snapshot()
                self.assertNotIn("Traceback", self.cli(expected=1))
                self.assertEqual(before, self.snapshot())
        self.cli("--out", self.deck, expected=2)
        self.assertEqual(before, self.snapshot())

    def test_existing_link_is_not_overwritten_or_followed_for_saving(self):
        self.notes.write_text(self.draft, encoding="utf-8")
        self.slides("开场", "问题", "结束")
        target = self.folder / "其他文件.md"
        try:
            self.revision.symlink_to(target)
        except OSError as exc:
            self.skipTest(str(exc))
        self.cli()
        self.assertTrue(self.revision.is_symlink())
        self.assertFalse(target.exists())
        self.assertTrue((self.folder / "分享 演示-口播稿-3.md").exists())


if __name__ == "__main__":
    unittest.main()
