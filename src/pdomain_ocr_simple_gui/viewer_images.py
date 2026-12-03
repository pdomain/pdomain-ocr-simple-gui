"""Old import path for :mod:`pdomain_ocr_simple_gui.jobs.viewer_images`, kept for installers and other callers."""

import sys

from pdomain_ocr_simple_gui.jobs import viewer_images as _moved

sys.modules[__name__] = _moved
