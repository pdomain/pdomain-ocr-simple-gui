"""Old import path for :mod:`pdomain_ocr_simple_gui.desktop_shell.ports`, kept for installers and other callers."""

import sys

from pdomain_ocr_simple_gui.desktop_shell import ports as _moved

sys.modules[__name__] = _moved
