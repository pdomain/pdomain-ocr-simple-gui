"""Old import path for :mod:`pdomain_ocr_simple_gui.desktop_shell.desktop_update_worker`, kept for installers and other callers."""

import sys

if __name__ == "__main__":
    import runpy

    _ = runpy.run_module(
        "pdomain_ocr_simple_gui.desktop_shell.desktop_update_worker", run_name="__main__", alter_sys=True
    )
else:
    from pdomain_ocr_simple_gui.desktop_shell import desktop_update_worker as _moved

    sys.modules[__name__] = _moved
