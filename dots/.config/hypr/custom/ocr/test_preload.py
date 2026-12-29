import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import ocr


class PreloadTests(unittest.TestCase):
    def test_cancel_does_not_copy_or_notify(self):
        with patch.object(sys, "argv", ["ocr", "--wait-for-image"]), \
             patch.object(sys, "stdin", io.StringIO("")), \
             patch.object(ocr, "preload", side_effect=RuntimeError("no model")), \
             patch.object(ocr, "notify") as notify, patch.object(ocr.subprocess, "run") as run:
            self.assertEqual(ocr.main(), 0)
            run.assert_not_called()
            notify.assert_not_called()

    def test_private_pipe_crop_and_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"test ' capture.png"
            path.write_bytes(b"sample")
            request = json.dumps([str(path), 1, 2, 3, 4])
            with patch.object(sys, "argv", ["ocr", "--wait-for-image", "--delete-input"]), \
                 patch.object(sys, "stdin", io.StringIO(request)), \
                 patch.object(ocr, "preload", return_value="ready") as load, \
                 patch.object(ocr, "extract", return_value={"text":"hello"}) as extract, \
                 patch.object(ocr, "notify"), patch.object(ocr.subprocess, "run") as run:
                self.assertEqual(ocr.main(), 0)
                self.assertEqual(extract.call_args.args[:2], (path, [1, 2, 3, 4]))
                self.assertEqual(extract.call_args.args[2].result(), "ready")
                load.assert_called_once()
                run.assert_called_once()
                self.assertFalse(path.exists())

    def test_bad_input(self):
        for data in [[], ["a", 1, 2, 3, True], [None, 1, 2, 3, 4], ["a", 0, "0", 1, 1]]:
            with self.assertRaises(ValueError):
                ocr.selection_request(io.StringIO(json.dumps(data)))
