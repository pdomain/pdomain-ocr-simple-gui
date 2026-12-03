"""Old import path for :mod:`pdomain_ocr_simple_gui.desktop_shell.instance`, kept for installers and other callers."""

import sys

from pdomain_ocr_simple_gui.desktop_shell import instance as _moved
from pdomain_ocr_simple_gui.desktop_shell.instance import InstanceRecord, request_instance

__all__ = ["InstanceRecord", "request_instance"]

sys.modules[__name__] = _moved
