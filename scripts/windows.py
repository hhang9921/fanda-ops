"""Cross-build a self-contained x64 Windows ZIP on the Intel Mac build host."""

from pathlib import Path
import hashlib, os, shutil, struct, subprocess, sys, tempfile, zipfile

os.chdir(Path(__file__).resolve().parents[1])
work = Path("build/cross").resolve()
work.mkdir(parents=True, exist_ok=True)
tools = work / "tools"
python = sys.executable
name = "帆搭运维"


def run(*args):
    subprocess.run(args, check=True)


def build(root):
    app = root / "app"
    app.mkdir(parents=True)
    runtime = root / "runtime"
    embed = work / "python.zip"
    if not embed.exists():
        run(
            "curl",
            "-fsSL",
            "https://www.python.org/ftp/python/3.13.9/python-3.13.9-embed-amd64.zip",
            "-o",
            embed,
        )
    if (
        hashlib.sha256(embed.read_bytes()).hexdigest()
        != "91d828c2da3a029b41699e918674a0cb379c02cf20dab9c501306885f837402a"
    ):
        raise ValueError("Unexpected Python archive")
    with zipfile.ZipFile(embed) as z:
        z.extractall(runtime)
    (runtime / "python313._pth").write_text(
        "python313.zip\n.\nLib/site-packages\n../app\nimport site\n"
    )
    wheels = root.parent / "wheels"
    run(
        python,
        "-m",
        "pip",
        "download",
        "--only-binary=:all:",
        "--python-version",
        "3.13",
        "--implementation",
        "cp",
        "--abi",
        "cp313",
        "--platform",
        "win_amd64",
        "-d",
        wheels,
        "-r",
        "requirements.txt",
        "tzdata",
        "--find-links",
        work / "wheels",
    )
    for wheel in wheels.glob("*.whl"):
        with zipfile.ZipFile(wheel) as z:
            z.extractall(runtime / "Lib/site-packages")
    for f in Path("src").glob("*.py"):
        shutil.copy(f, app)
    shutil.copytree("src/icons", app / "icons", ignore=shutil.ignore_patterns(".*"))
    for folder in ("brand", "locales"):
        shutil.copytree(Path("src") / folder, app / folder)
    for f in ("theme.qss", "Lucide-LICENSE"):
        shutil.copy(Path("src") / f, app)
    shutil.copy("scripts/win_start.py", app / "start.py")
    (root / "self-test.cmd").write_bytes(b"""@echo off
setlocal
cd /d "%~dp0"
set "JL_HOME=%TEMP%\\jl-test-%RANDOM%-%RANDOM%"
runtime\\python.exe -B -X utf8 app\\start.py --smoke-test
if errorlevel 1 goto failed
if not exist "%JL_HOME%\\drivers.txt" goto failed
echo PASS
pause
exit /b 0
:failed
echo FAIL
pause
exit /b 1
""".replace(b"\n", b"\r\n"))
    zig = tools / "ziglang/zig"
    if not zig.exists():
        run(
            python,
            "-m",
            "pip",
            "install",
            "--target",
            tools,
            "ziglang==0.13.0",
            "pefile",
        )
    target = ["-target", "x86_64-windows-gnu", "-O2", "-s"]
    exports = work / "jl.def"
    exports.write_text("EXPORTS\ncpu_usage\nbyte_rate\n")
    run(
        zig,
        "c++",
        *target,
        "-fno-exceptions",
        "-std=c++20",
        "-c",
        "src/core.cpp",
        "-o",
        work / "core.o",
    )
    run(zig, "cc", *target, "-shared", work / "core.o", exports, "-o", app / "jl.dll")
    ico = Path("src/brand/app.ico").read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", ico)
    assert (reserved, kind) == (0, 1) and count

    # Win32 resource header followed by aligned RT_ICON and RT_GROUP_ICON data.
    def resource(kind, index, payload):
        header = struct.pack(
            "<IIHHHHIHHII",
            len(payload),
            32,
            65535,
            kind,
            65535,
            index,
            0,
            0x1030 if kind else 0,
            0,
            0,
            0,
        )
        return header + payload + bytes(-len(payload) % 4)

    group = struct.pack("<HHH", 0, 1, count)
    images = resource(0, 0, b"")
    for i in range(1, count + 1):
        offset = 6 + (i - 1) * 16
        length, start = struct.unpack_from("<II", ico, offset + 8)
        assert start + length <= len(ico)
        group += ico[offset : offset + 12] + struct.pack("<H", i)
        images += resource(3, i, ico[start : start + length])
    res = work / "logo.res"
    res.write_bytes(images + resource(14, 1, group))
    run(
        zig,
        "cc",
        *target,
        "-Wl,--subsystem,windows",
        "scripts/windows.c",
        res,
        "-o",
        root / (name + ".exe"),
    )
    (app / "core.lib").unlink(missing_ok=True)
    sys.path.insert(0, str(tools))
    import pefile

    for f in [
        root / (name + ".exe"),
        app / "jl.dll",
        runtime / "pythonw.exe",
        runtime / "Lib/site-packages/PySide6/plugins/platforms/qwindows.dll",
        *runtime.rglob("*.pyd"),
    ]:
        with pefile.PE(str(f), fast_load=True) as pe:
            assert pe.FILE_HEADER.Machine == 0x8664, f
            if f.suffix == ".exe":
                assert pe.OPTIONAL_HEADER.Subsystem == 2
                if f.stem == name:
                    pe.parse_data_directories(directories=[2])
                    assert {3, 14} <= {
                        e.id for e in pe.DIRECTORY_ENTRY_RESOURCE.entries
                    }
            if f.name == "jl.dll":
                pe.parse_data_directories(directories=[0])
                assert {b"cpu_usage", b"byte_rate"} <= {
                    e.name for e in pe.DIRECTORY_ENTRY_EXPORT.symbols
                }
    archive = root.parent / "win.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
        for f in root.rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(root.parent))
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
    Path("交付").mkdir(exist_ok=True)
    archive.replace(Path("交付") / (name + "-Windows-10-11-x64.zip"))


(work / "wheels").mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=work) as tmp:
    build(Path(tmp) / name)
