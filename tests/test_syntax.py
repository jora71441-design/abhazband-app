import pathlib
import py_compile
import tempfile
import unittest


REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
IGNORED_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules"}


def _iter_python_files(root: pathlib.Path):
    for path in sorted(root.rglob("*.py")):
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


if __name__ == "__main__":
    unittest.main()
