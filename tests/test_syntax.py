import pathlib
import py_compile
import shutil
import subprocess
import tempfile
import unittest


REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
IGNORED_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules"}


def _iter_python_files(root: pathlib.Path):
    for path in sorted(root.rglob("*.py")):
        if any(part in IGNORED_DIRS for part in path.relative_to(root).parts):
            continue
        yield path


def _iter_js_files(root: pathlib.Path):
    js_dir = root / "js"
    if not js_dir.is_dir():
        return
    for path in sorted(js_dir.rglob("*.js")):
        if any(part in IGNORED_DIRS for part in path.relative_to(root).parts):
            continue
        yield path


class TestPythonSyntax(unittest.TestCase):
    def test_all_python_files_compile(self):
        py_files = list(_iter_python_files(REPO_ROOT))
        self.assertGreater(len(py_files), 0, "Expected Python files in repository")

        rel_paths = {p.relative_to(REPO_ROOT).as_posix() for p in py_files}
        for core_file in ("bot.py", "aggregator.py", "moderation.py", "shops.py", "github_uploader.py"):
            self.assertIn(core_file, rel_paths)

        with tempfile.TemporaryDirectory() as tmpdir:
            for idx, path in enumerate(py_files):
                rel = path.relative_to(REPO_ROOT).as_posix()
                with self.subTest(file=rel):
                    out_pyc = pathlib.Path(tmpdir) / f"mod_{idx}.pyc"
                    py_compile.compile(str(path), cfile=str(out_pyc), doraise=True)


class TestJavaScriptSyntax(unittest.TestCase):
    def test_all_js_files_pass_node_check(self):
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node binary is not available in PATH")

        js_files = list(_iter_js_files(REPO_ROOT))
        self.assertGreater(len(js_files), 0, "Expected JS files in js/")

        rel_paths = {p.relative_to(REPO_ROOT).as_posix() for p in js_files}
        for core_js in ("js/config.js", "js/data.js", "js/utils.js", "js/supabase.js", "js/render.js", "js/app.js"):
            self.assertIn(core_js, rel_paths)

        for path in js_files:
            rel = path.relative_to(REPO_ROOT).as_posix()
            with self.subTest(file=rel):
                proc = subprocess.run(
                    [node_bin, "--check", str(path)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"node --check failed for {rel}:\n{proc.stderr or proc.stdout}",
                )


if __name__ == "__main__":
    unittest.main()
