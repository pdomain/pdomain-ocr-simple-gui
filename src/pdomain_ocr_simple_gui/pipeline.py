"""Old import path for :mod:`pdomain_ocr_simple_gui.jobs.pipeline`, kept for installers and other callers."""

import sys

from pdomain_ocr_simple_gui.jobs import pipeline as _moved

sys.modules[__name__] = _moved
