import json
import runpy
import tempfile
import unittest
from pathlib import Path

export = runpy.run_path(str(Path(__file__).with_name("export-todos.py")))["export"]

class ArchiveTests(unittest.TestCase):
    def test_export_is_private_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "todo.json"
            dest = source.with_name("recovered.json")
            original = [{"content": f"Item {i}\n✓", "done": i < 2} for i in range(5)]
            data = json.dumps(original)
            source.write_text(data)
            export(source, dest)
            self.assertEqual(json.loads(dest.read_text()),
                             [{"title": v["content"], "done": v["done"]} for v in original])
            self.assertEqual(dest.stat().st_mode & 0o077, 0)
            for path in (dest, source):
                with self.assertRaises(FileExistsError):
                    export(source, path)
            self.assertEqual(source.read_text(), data)
