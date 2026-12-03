"""Old import path for :mod:`pdomain_ocr_simple_gui.uninstall.support`, kept for installers and other callers."""

import sys

if __name__ == "__main__":
    import runpy

    _ = runpy.run_module("pdomain_ocr_simple_gui.uninstall.support", run_name="__main__", alter_sys=True)
else:
    from pdomain_ocr_simple_gui.uninstall import support as _moved

    sys.modules[__name__] = _moved
