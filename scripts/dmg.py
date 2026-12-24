"""Build a drag-to-Applications disk image from a tested archive on macOS."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

import dmgbuild
from ds_store import DSStore
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

os.chdir(Path(__file__).resolve().parents[1])
name = "帆搭运维"
app = name + ".app"
positions = {app: (145, 153), "Applications": (455, 153)}
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--arch", choices=("x86_64", "universal2"), default="universal2")
arch = parser.parse_args().arch
architectures = ["x86_64", "arm64"] if arch == "universal2" else ["x86_64"]
archive = Path("交付") / f"{name}-macOS-{arch}.zip"


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def background(folder):
    renderer = QSvgRenderer(
        b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 340">
      <rect width="600" height="340" fill="#ededed"/>
      <path d="M271 140 H294 V121 L329 153 L294 185 V166 H271 Z"
       fill="none" stroke="#646464" stroke-width="1.6" stroke-dasharray="4 2" stroke-linejoin="round"/>
    </svg>"""
    )
    for scale, suffix in [(1, ""), (2, "@2x")]:
        image = QImage(600 * scale, 340 * scale, QImage.Format_RGB32)
        with QPainter(image) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            renderer.render(painter)
        if not image.save(str(folder / f"arrow{suffix}.png")):
            raise RuntimeError("无法写入安装背景")
    return str(folder / "arrow.png")


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    run("ditto", "-x", "-k", archive, stage)
    source = stage / app
    image = stage / "installer.dmg"
    dmgbuild.build_dmg(
        str(image),
        name,
        settings={
            "files": [str(source)],
            "symlinks": {"Applications": "/Applications"},
            "icon": str(source / "Contents/Resources/app.icns"),
            "background": background(stage),
            "window_rect": ((200, 160), (600, 340)),
            "icon_size": 96,
            "text_size": 13,
            "icon_locations": positions,
            "format": "UDZO",
        },
    )
    run("hdiutil", "verify", image)
    mount = stage / "volume"
    run("hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, image)
    try:
        assert (mount / "Applications").readlink() == Path("/Applications")
        assert (mount / ".background.tiff").is_file()
        with DSStore.open(str(mount / ".DS_Store"), "r") as store:
            for item, pos in positions.items():
                assert tuple(store[item]["Iloc"]) == pos
            assert store["."]["icvp"]["backgroundType"] == 2
        installed = stage / "Applications" / app
        run("ditto", mount / app, installed)
        run("codesign", "--verify", "--deep", "--strict", installed)
        exe = installed / "Contents/MacOS" / name
        run("lipo", exe, "-verify_arch", *architectures)
        run(
            exe,
            "--smoke-test",
            env=dict(
                os.environ, QT_QPA_PLATFORM="offscreen", JL_HOME=str(stage / "smoke")
            ),
        )
        assert (stage / "smoke/drivers.txt").stat().st_size
    finally:
        run("hdiutil", "detach", mount)
    target = archive.with_suffix(".dmg")
    run("ditto", image, target)
    print(target)
    run("sh", "scripts/checksums.sh")
