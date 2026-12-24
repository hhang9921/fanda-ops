from pathlib import Path
import os, sys, subprocess as sp, tempfile

os.chdir(Path(__file__).resolve().parents[1])


def run(*args):
    sp.run(args, check=True)


universal = "--universal" in sys.argv
if sys.platform == "darwin":
    lib = "build/cross/libjl.dylib" if universal else "src/libjl.dylib"
    run(
        "clang++",
        *(
            ["-arch", "arm64", "-arch", "x86_64", "-mmacosx-version-min=13.0"]
            if universal
            else []
        ),
        "-O2",
        "-std=c++20",
        "-dynamiclib",
        "src/core.cpp",
        "-o",
        lib,
    )
elif sys.platform == "win32":
    lib = "jl.dll"
    run("cmake", "-S", ".", "-B", "build/native")
    run("cmake", "--build", "build/native", "--config", "Release")
    import shutil

    shutil.copy("build/native/Release/" + lib, "src/" + lib)
    lib = "src/" + lib
else:
    raise SystemExit("macOS / Windows only")
if "--core" in sys.argv:
    sys.exit(0)
# PyInstaller lazy imports can reopen the executable. Never replace a live bundle.
dist = Path("dist").resolve()
dist.mkdir(exist_ok=True)
output = Path(tempfile.mkdtemp(dir=dist, prefix="release-"))
extra = ["--icon", "src/brand/app.ico"]
if sys.platform == "darwin":
    extra = [
        "--icon",
        "src/brand/app.icns",
        "--osx-bundle-identifier",
        "com.jilian.services",
    ]
run(
    sys.executable,
    "-m",
    "PyInstaller",
    *extra,
    *(
        ["--target-arch", "universal2", "--workpath", "build/cross/work", "--clean"]
        if universal
        else []
    ),
    "--exclude-module",
    "pytest",
    "--exclude-module",
    "asyncssh",
    "--distpath",
    str(output),
    "--noconfirm",
    "--windowed",
    "--name",
    "帆搭运维",
    "--add-data",
    "src/icons:icons",
    "--add-data",
    "src/Lucide-LICENSE:.",
    "--add-data",
    "src/brand:brand",
    "--add-data",
    "src/locales:locales",
    "--add-data",
    "src/theme.qss:.",
    "--add-binary",
    lib + ":.",
    "--hidden-import",
    "PySide6.QtSvg",
    "--hidden-import",
    "psycopg_binary",
    "--exclude-module",
    "keyring",
    "--collect-all",
    "pyte",
    "--collect-all",
    "psycopg_binary",
    "--exclude-module",
    "PySide6.QtNetwork",
    "--exclude-module",
    "PySide6.QtQml",
    "src/main.py",
)

(dist / ("universal-path.txt" if universal else "build-path.txt")).write_text(
    output.name
)
