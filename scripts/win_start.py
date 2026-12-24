import ctypes
import os
import sys
import traceback
from pathlib import Path

try:
    base = Path(__file__).resolve().parents[1]
    qt = base / "runtime" / "Lib" / "site-packages" / "PySide6"
    dll_dir = os.add_dll_directory(str(qt))
    os.environ["QT_PLUGIN_PATH"] = str(qt / "plugins")
    from main import main

    sys.exit(main())
except Exception:
    if sys.stderr is not None:
        raise
    ctypes.windll.user32.MessageBoxW(
        None, traceback.format_exc(), "帆搭运维启动失败", 16
    )
    sys.exit(1)
