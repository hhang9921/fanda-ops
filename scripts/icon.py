"""Stage the supplied, theme-independent installation icons for manual builds."""

from pathlib import Path
from shutil import copyfile

root = Path(__file__).resolve().parents[1]
(root / "build").mkdir(exist_ok=True)
for name in ("app.icns", "app.ico", "app.png"):
    copyfile(root / "src" / "brand" / name, root / "build" / name)
