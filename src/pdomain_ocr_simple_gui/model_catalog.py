"""Page layout files required by the GUI's PP-DocLayout-Plus-L detector."""

from pdomain_book_tools.hf.models import LAYOUT_MODEL_FILES

__all__ = ["LAYOUT_MODEL", "LAYOUT_MODEL_FILES", "LAYOUT_REPO", "LAYOUT_REVISION"]

LAYOUT_MODEL = "pp-doclayout-plus-l"
# The adapter imports torch and transformers. Keep this descriptor lightweight
# so cache checks can run without loading the layout engine.
LAYOUT_REPO = "CT2534/PP-DocLayout_plus-L"
LAYOUT_REVISION = "32d3ea36944213ce46f157e9255852620e30eeca"
