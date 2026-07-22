import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide2.QtWidgets import QApplication

from plat_optics.ui.widgets.common import pixmap_from_cv


class ImageConversionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_bgr_image_converts_without_non_contiguous_buffer_error(self):
        bgr = np.array(
            [
                [[0, 0, 255], [0, 255, 0]],
                [[255, 0, 0], [255, 255, 255]],
            ],
            dtype=np.uint8,
        )

        pixmap = pixmap_from_cv(bgr)
        image = pixmap.toImage()

        self.assertEqual((pixmap.width(), pixmap.height()), (2, 2))
        self.assertEqual(image.pixelColor(0, 0).getRgb()[:3], (255, 0, 0))
        self.assertEqual(image.pixelColor(0, 1).getRgb()[:3], (0, 0, 255))

    def test_grayscale_image_still_converts(self):
        grayscale = np.array([[0, 127], [200, 255]], dtype=np.uint8)

        pixmap = pixmap_from_cv(grayscale)

        self.assertEqual((pixmap.width(), pixmap.height()), (2, 2))


if __name__ == "__main__":
    unittest.main()
