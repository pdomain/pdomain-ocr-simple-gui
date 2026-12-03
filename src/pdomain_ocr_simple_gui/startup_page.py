"""Old import path for :mod:`pdomain_ocr_simple_gui.desktop_shell.startup_page`, kept for installers and other callers."""

import sys

if __name__ == "__main__":
    import runpy

    _ = runpy.run_module(
        "pdomain_ocr_simple_gui.desktop_shell.startup_page", run_name="__main__", alter_sys=True
    )
else:
    from pdomain_ocr_simple_gui.desktop_shell import startup_page as _moved

    sys.modules[__name__] = _moved
