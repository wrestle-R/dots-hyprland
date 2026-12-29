"""Run in the OCR environment to exercise the real image libraries."""
import unittest

import ocr

try:
    import cv2
    import numpy as np
    from PIL import Image
except ImportError:
    cv2 = None


@unittest.skipIf(cv2 is None, "requires the OCR runtime")
class PixelTests(unittest.TestCase):
    def test_tiles_match_whole_crop_at_both_boundaries(self):
        # Include partial tiles, alpha, a contrasting border and a dark background.
        pixels = np.zeros((271, 4111, 4), dtype=np.uint8)
        pixels[:, :, 3] = 73
        pixels[:5, :, :3] = 255
        pixels[130:140, :, :3] = [212, 250, 231]
        pixels[:, 4100:, :3] = [17, 31, 225]
        for mode in ("RGB", "RGBA", "L"):
            with self.subTest(mode=mode):
                image = Image.fromarray(pixels).convert(mode)
                actual, flags = ocr.prepare(image, (7, 5, 4101, 263))
                reference = np.asarray(image.crop((7, 5, 4108, 268)).convert("RGB"))
                self.assertEqual(flags, {"inverted_dark": True})
                np.testing.assert_array_equal(actual, 255 - reference[:, :, ::-1])

    def test_ink_levels_match_linear_percentiles(self):
        rng = np.random.default_rng(1234)
        for size in [1, 2, 5, 6, 10, 11, 12, 51, 72, 256, 2048]:
            for limit in (2, 256):
                gray = rng.integers(0, limit, size=(1, size), dtype=np.uint8)
                np.testing.assert_array_equal(ocr._ink_levels(gray), np.percentile(gray, [90, 10]))

    def test_ink_edges_use_original_coordinates(self):
        pixels = np.full((80, 120, 3), 255, dtype=np.uint8)
        pixels[10:26, 20:42] = 0
        boxes = [[[10, 8], [55, 29]], [[101, 66], [135, 85]], [[122, 66], [135, 85]]]
        self.assertEqual(ocr.ink_edges(pixels, boxes), [(20, 42), (101, 120), (122, 120)])

    def test_light_and_invalid_regions(self):
        image = Image.new("RGB", (13, 21), (240, 210, 191))
        actual, flags = ocr.prepare(image)
        self.assertFalse(flags["inverted_dark"])
        self.assertEqual(actual[0, 0].tolist(), [191, 210, 240])
        for crop in [(-1, 0, 1, 1), (0, 0, 0, 2), (1, 0, 13, 1), (0, 1, 1, 21)]:
            with self.assertRaises(ValueError):
                ocr.prepare(image, crop)
