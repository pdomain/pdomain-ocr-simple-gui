"""Old import path for :mod:`pdomain_ocr_simple_gui.desktop_shell.desktop_runtime`, kept for installers and other callers."""

import sys

from pdomain_ocr_simple_gui.desktop_shell import desktop_runtime as _moved

sys.modules[__name__] = _moved
