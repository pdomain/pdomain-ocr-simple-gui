"""Old import path for :mod:`pdomain_ocr_simple_gui.jobs.page_words`, kept for installers and other callers."""

import sys

from pdomain_ocr_simple_gui.jobs import page_words as _moved

sys.modules[__name__] = _moved
