"""Old import path for :mod:`pdomain_ocr_simple_gui.jobs.job_status`, kept for installers and other callers."""

import sys

from pdomain_ocr_simple_gui.jobs import job_status as _moved

sys.modules[__name__] = _moved
